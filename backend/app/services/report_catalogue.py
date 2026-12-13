"""The report catalogue: what each report contains and how its rows are worked out.

Every report is a database query or a call to the service that already shows the same
data in its own module, run as the person asking (or a schedule's owner), with their
permissions. Each needs ``reports.run`` and the permission that opens its data
(``Report.permission``). Reports leave out sensitive personal fields (date of birth,
personal contact details), free text (reasons, assessments, comments) and ratings.
"""

import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.core.errors import BusinessRuleError
from app.models import (
    Application,
    Department,
    Employee,
    JobRequisition,
    LeaveAdjustment,
    LeaveRequest,
    LeaveType,
    PerformanceCycle,
    PerformanceReview,
    Vacancy,
)
from app.models.enums import (
    ApplicationStage,
    CycleStatus,
    EmploymentStatus,
    LeaveRequestStatus,
    VacancyStatus,
)
from app.services.audit import Actor
from app.services.exports import Column

MAX_ROWS = 100_000
MAX_CUSTOM_DAYS = 3 * 366


def label(value: object) -> str:
    """``on_leave`` → "On leave"."""
    text = str(getattr(value, "value", value) or "")
    return text.replace("_", " ").capitalize()


# --- Periods -------------------------------------------------------------------------------

PERIODS: dict[str, str] = {
    "this_month": "This month so far",
    "last_month": "Last month",
    "last_3_months": "The last 3 whole months",
    "last_12_months": "The last 12 whole months",
    "this_year": "This year so far",
    "last_year": "Last year",
    "custom": "Dates you choose",
}


def _month_start(d: date, back: int = 0) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 - back, 12)
    return date(y, m + 1, 1)


def resolve_period(preset: str, today: date, start: date | None = None,
                   end: date | None = None) -> tuple[date, date]:
    """A preset is worked out from ``today`` (a schedule's run date, in the organisation's
    time zone), so a scheduled "last month" always means the month before it ran."""
    first = today.replace(day=1)
    match preset:
        case "this_month":
            return first, today
        case "last_month":
            return _month_start(today, 1), first - timedelta(days=1)
        case "last_3_months":
            return _month_start(today, 3), first - timedelta(days=1)
        case "last_12_months":
            return _month_start(today, 12), first - timedelta(days=1)
        case "this_year":
            return date(today.year, 1, 1), today
        case "last_year":
            return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
        case "custom":
            if start is None or end is None:
                raise BusinessRuleError("Choose a start and an end date")
            if start > end:
                raise BusinessRuleError("The start date is after the end date")
            if (end - start).days + 1 > MAX_CUSTOM_DAYS:
                raise BusinessRuleError("Choose a range of at most three years")
            return start, end
    raise BusinessRuleError(f"Unknown period {preset!r}")


# --- Definitions ---------------------------------------------------------------------------

@dataclass
class Context:
    db: Session
    actor: Actor  # the person the report runs as
    permissions: frozenset[str]
    today: date
    start: date | None = None
    end: date | None = None
    department_id: uuid.UUID | None = None
    include_former: bool = False
    # Reports that add their own total rows (headcount's "All departments") leave them out
    # for a custom summary, which works out its own, so nothing is counted twice.
    total_rows: bool = True


@dataclass(frozen=True)
class Report:
    key: str
    name: str
    description: str
    permission: str
    columns: tuple[Column, ...]
    build: Callable[[Context], list[list]]
    period: str | None = None  # the default preset; None for a report "as of today"
    periods: tuple[str, ...] = tuple(PERIODS)
    max_days: int | None = None
    department: bool = True
    former: bool = False  # offers "include people who have left"
    notes: tuple[str, ...] = field(default_factory=tuple)


def _names(db: Session, org_id: uuid.UUID) -> dict[uuid.UUID, str]:
    return dict(db.execute(select(Department.id, Department.name)
                           .where(Department.organisation_id == org_id)).all())


def _dept(ctx: Context, column):
    return [column == ctx.department_id] if ctx.department_id else []


# Employees ---------------------------------------------------------------------------------

def _employees(ctx: Context) -> list[list]:
    mgr = aliased(Employee)
    stmt = (select(Employee, Department.name, mgr.first_name, mgr.last_name)
            .outerjoin(Department, Department.id == Employee.department_id)
            .outerjoin(mgr, mgr.id == Employee.manager_id)
            .where(Employee.organisation_id == ctx.actor.organisation_id,
                   *_dept(ctx, Employee.department_id))
            .order_by(Employee.last_name, Employee.first_name, Employee.employee_number))
    if not ctx.include_former:
        stmt = stmt.where(Employee.employment_status != EmploymentStatus.TERMINATED)
    return [[e.employee_number, e.first_name, e.last_name, e.preferred_name, e.job_title,
             dname, f"{mf} {ml}" if mf else None, label(e.employment_type),
             label(e.employment_status), e.hire_date, e.termination_date, e.work_email,
             e.work_location]
            for e, dname, mf, ml in ctx.db.execute(stmt)]


# Headcount ---------------------------------------------------------------------------------

def _headcount(ctx: Context) -> list[list]:
    from app.services.analytics import WORKFORCE_SQL
    org = ctx.actor.organisation_id
    names = _names(ctx.db, org)
    rows = ctx.db.execute(WORKFORCE_SQL, {
        "org": org, "dept": ctx.department_id, "first": ctx.start.replace(day=1),
        "last": ctx.end.replace(day=1), "today": min(ctx.end, ctx.today)}).all()
    by_month: dict[str, list] = defaultdict(list)
    for month, dept_id, headcount, hires, exits, _first_year in rows:
        if headcount or hires or exits:
            by_month[month].append((names.get(dept_id, "No department"), headcount, hires,
                                    exits))
    out = []
    for month in sorted(by_month):
        items = sorted(by_month[month])
        out += [[month, d, h, n, x] for d, h, n, x in items]
        if not ctx.department_id and ctx.total_rows:
            out.append([month, "All departments", sum(i[1] for i in items),
                        sum(i[2] for i in items), sum(i[3] for i in items)])
    return out


# Leave -------------------------------------------------------------------------------------

def _leave_taken(ctx: Context) -> list[list]:
    from app.services.leave import _holidays, working_days
    org = ctx.actor.organisation_id
    holidays = {h.holiday_date for h in _holidays(ctx.db, org, ctx.start, ctx.end)}
    stmt = (select(LeaveRequest, Employee, LeaveType.name, Department.name)
            .join(Employee, Employee.id == LeaveRequest.employee_id)
            .join(LeaveType, LeaveType.id == LeaveRequest.leave_type_id)
            .outerjoin(Department, Department.id == Employee.department_id)
            .where(LeaveRequest.organisation_id == org,
                   LeaveRequest.status == LeaveRequestStatus.APPROVED,
                   LeaveRequest.start_date <= ctx.end, LeaveRequest.end_date >= ctx.start,
                   *_dept(ctx, Employee.department_id))
            .order_by(LeaveRequest.start_date, Employee.last_name, Employee.first_name))
    out = []
    for req, emp, type_name, dname in ctx.db.execute(stmt):
        first, last = max(req.start_date, ctx.start), min(req.end_date, ctx.end)
        inside = (Decimal(req.days) if (first, last) == (req.start_date, req.end_date)
                  else working_days(first, last, holidays))
        out.append([emp.employee_number, emp.full_name, dname, type_name, req.start_date,
                    req.end_date, "Yes" if req.half_day else "No", float(req.days),
                    float(inside)])
    return out


def _leave_balances(ctx: Context) -> list[list]:
    """The figures the leave pages show (services.leave.compute_balance), worked out for
    everyone at once."""
    from app.services.leave import accrued_entitlement, balance_date, prorated_entitlement
    org, year = ctx.actor.organisation_id, ctx.today.year
    through = balance_date(year, ctx.today)
    emps = list(ctx.db.execute(
        select(Employee, Department.name)
        .outerjoin(Department, Department.id == Employee.department_id)
        .where(Employee.organisation_id == org,
               Employee.employment_status != EmploymentStatus.TERMINATED,
               *_dept(ctx, Employee.department_id))
        .order_by(Employee.last_name, Employee.first_name, Employee.employee_number)))
    types = list(ctx.db.scalars(select(LeaveType).where(LeaveType.organisation_id == org,
                                                        LeaveType.is_active)
                                .order_by(LeaveType.name)))
    ids = [e.id for e, _ in emps]
    if not ids or not types:
        return []
    sums: dict[tuple, Decimal] = defaultdict(Decimal)
    for emp_id, type_id, status, days in ctx.db.execute(
            select(LeaveRequest.employee_id, LeaveRequest.leave_type_id, LeaveRequest.status,
                   func.sum(LeaveRequest.days))
            .where(LeaveRequest.employee_id.in_(ids),
                   LeaveRequest.status.in_((LeaveRequestStatus.APPROVED,
                                            LeaveRequestStatus.PENDING)),
                   func.extract("year", LeaveRequest.start_date) == year)
            .group_by(LeaveRequest.employee_id, LeaveRequest.leave_type_id,
                      LeaveRequest.status)):
        sums[(emp_id, type_id, LeaveRequestStatus(status))] = Decimal(days)
    adjust: dict[tuple, Decimal] = defaultdict(Decimal)
    for emp_id, type_id, days in ctx.db.execute(
            select(LeaveAdjustment.employee_id, LeaveAdjustment.leave_type_id,
                   func.sum(LeaveAdjustment.days))
            .where(LeaveAdjustment.employee_id.in_(ids), LeaveAdjustment.year == year)
            .group_by(LeaveAdjustment.employee_id, LeaveAdjustment.leave_type_id)):
        adjust[(emp_id, type_id)] = Decimal(days)
    out = []
    for emp, dname in emps:
        for lt in types:
            taken = sums[(emp.id, lt.id, LeaveRequestStatus.APPROVED)]
            pending = sums[(emp.id, lt.id, LeaveRequestStatus.PENDING)]
            adj = adjust[(emp.id, lt.id)]
            entitlement = accrued = available = None
            if lt.tracks_balance:
                annual = Decimal(lt.annual_entitlement_days)
                entitlement = prorated_entitlement(annual, year, emp.hire_date,
                                                   emp.termination_date)
                accrued = accrued_entitlement(annual, year, emp.hire_date,
                                              emp.termination_date, lt.accrual, through)
                available = accrued + adj - taken - pending
            out.append([emp.employee_number, emp.full_name, dname, lt.name, year,
                        _f(entitlement), _f(accrued), float(adj), float(taken), float(pending),
                        _f(available)])
    return out


def _f(x: Decimal | None) -> float | None:
    return None if x is None else float(x)


# Attendance --------------------------------------------------------------------------------

def _absence(ctx: Context) -> list[list]:
    from app.services.attendance import absence_report
    report = absence_report(ctx.db, ctx.actor, ctx.permissions, start=ctx.start, end=ctx.end)
    info = _people(ctx, [r.employee.id for r in report.rows])
    return [[*info[r.employee.id][:3], r.date] for r in report.rows
            if r.employee.id in info]


def _people(ctx: Context, ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple]:
    """Number, name and department for employees, within the department filter."""
    if not ids:
        return {}
    rows = ctx.db.execute(
        select(Employee.id, Employee.employee_number, Employee.first_name, Employee.last_name,
               Department.name)
        .outerjoin(Department, Department.id == Employee.department_id)
        .where(Employee.id.in_(set(ids)), *_dept(ctx, Employee.department_id)))
    return {i: (num, f"{first} {last}", dname) for i, num, first, last, dname in rows}


# Learning ----------------------------------------------------------------------------------

STATE_LABEL = {"overdue": "Overdue", "expired": "Expired", "missing": "Not assigned",
               "expiring": "Expiring soon", "assigned": "Assigned, not yet due"}


def _training(ctx: Context) -> list[list]:
    from app.services.learning import compliance
    report = compliance(ctx.db, ctx.actor, ctx.permissions)
    info = _people(ctx, [i.employee.id for c in report.courses for i in c.items])
    out = []
    for course in report.courses:
        for item in course.items:
            if item.employee.id in info:
                out.append([course.course.title, *info[item.employee.id][:3],
                            STATE_LABEL.get(item.state, label(item.state)), item.due_date,
                            item.expires_on])
    return out


# Recruitment -------------------------------------------------------------------------------

STAGES = (ApplicationStage.APPLIED, ApplicationStage.SCREENING, ApplicationStage.INTERVIEW,
          ApplicationStage.OFFER, ApplicationStage.HIRED, ApplicationStage.REJECTED,
          ApplicationStage.WITHDRAWN)


def _vacancies(ctx: Context) -> list[list]:
    org = ctx.actor.organisation_id
    vacs = list(ctx.db.execute(
        select(Vacancy, Department.name)
        .join(JobRequisition, JobRequisition.id == Vacancy.requisition_id)
        .outerjoin(Department, Department.id == JobRequisition.department_id)
        .where(Vacancy.organisation_id == org, Vacancy.status == VacancyStatus.OPEN,
               *_dept(ctx, JobRequisition.department_id))))
    counts: dict[tuple, int] = {}
    if vacs:
        counts = {(v, ApplicationStage(st)): n for v, st, n in ctx.db.execute(
            select(Application.vacancy_id, Application.stage, func.count())
            .where(Application.vacancy_id.in_([v.id for v, _ in vacs]))
            .group_by(Application.vacancy_id, Application.stage))}
    out = []
    for v, dname in vacs:
        opened = (v.opened_at or v.created_at).date()
        per_stage = [counts.get((v.id, st), 0) for st in STAGES]
        out.append([v.title, dname, v.location, opened, max(0, (ctx.today - opened).days),
                    v.closes_on, sum(per_stage), *per_stage])
    out.sort(key=lambda r: (-r[4], r[0]))
    return out


# Performance -------------------------------------------------------------------------------

def _reviews(ctx: Context) -> list[list]:
    org = ctx.actor.organisation_id
    reviewer = aliased(Employee)
    stmt = (select(PerformanceReview, PerformanceCycle.name, Employee, Department.name,
                   reviewer.first_name, reviewer.last_name)
            .join(PerformanceCycle, PerformanceCycle.id == PerformanceReview.cycle_id)
            .join(Employee, Employee.id == PerformanceReview.employee_id)
            .outerjoin(Department, Department.id == Employee.department_id)
            .outerjoin(reviewer, reviewer.id == PerformanceReview.reviewer_id)
            .where(PerformanceReview.organisation_id == org,
                   PerformanceCycle.status != CycleStatus.DRAFT,
                   PerformanceCycle.starts_on <= ctx.end, PerformanceCycle.ends_on >= ctx.start,
                   *_dept(ctx, Employee.department_id))
            .order_by(PerformanceCycle.starts_on, PerformanceCycle.name, Employee.last_name,
                      Employee.first_name))
    return [[cycle, e.employee_number, e.full_name, dname,
             f"{rf} {rl}" if rf else None, label(r.status), _day(r.self_submitted_at),
             _day(r.manager_submitted_at), _day(r.acknowledged_at)]
            for r, cycle, e, dname, rf, rl in ctx.db.execute(stmt)]


def _day(moment) -> date | None:
    return moment.date() if moment else None


# --- The catalogue -------------------------------------------------------------------------

C = Column
PERSON = (C("employee_number", "Employee number"), C("employee", "Employee"),
          C("department", "Department"))

REPORTS: dict[str, Report] = {r.key: r for r in [
    Report(
        "employees", "Employee list",
        "Everyone employed now, with their job, department, manager, employment type, status "
        "and dates.",
        "employees.read",
        (C("employee_number", "Employee number"), C("first_name", "First name"),
         C("last_name", "Last name"), C("preferred_name", "Preferred name"),
         C("job_title", "Job title"), C("department", "Department"), C("manager", "Manager"),
         C("employment_type", "Employment type"), C("status", "Status"),
         C("hire_date", "Hire date", "date"), C("termination_date", "Last day", "date"),
         C("work_email", "Work email"), C("location", "Location")),
        _employees, former=True,
        notes=("Directory fields only: no date of birth or personal contact details.",)),
    Report(
        "headcount", "Headcount and turnover by month",
        "Headcount at each month end, with hires and exits, by department and in total.",
        "analytics.read",
        (C("month", "Month"), C("department", "Department"),
         C("headcount", "Headcount at month end", "integer"), C("hires", "Hires", "integer"),
         C("exits", "Exits", "integer")),
        _headcount, period="last_12_months",
        notes=("Covers every calendar month the period touches; the current month counts to "
               "today.", "People are counted in their current department.")),
    Report(
        "leave_taken", "Leave taken",
        "Approved leave that falls in the period, with the working days inside it.",
        "leave.read_all",
        (*PERSON, C("leave_type", "Leave type"), C("start_date", "First day", "date"),
         C("end_date", "Last day", "date"), C("half_day", "Half day"),
         C("days", "Days requested", "number"), C("days_in_period", "Days in period", "number")),
        _leave_taken, period="last_month",
        notes=("Leave that starts before or ends after the period counts only its working "
               "days inside it.", "Reasons for leave aren't included.")),
    Report(
        "leave_balances", "Leave balances",
        "This year's entitlement, accrued days, adjustments, days taken and pending, and what's "
        "left, for every current employee and leave type.",
        "leave.read_all",
        (*PERSON, C("leave_type", "Leave type"), C("year", "Year", "integer"),
         C("entitlement", "Entitlement", "number"), C("accrued", "Accrued to date", "number"),
         C("adjustments", "Adjustments", "number"), C("taken", "Taken", "number"),
         C("pending", "Pending", "number"), C("available", "Available", "number")),
        _leave_balances,
        notes=("The same figures as the leave pages. Leave types that don't track a balance "
               "show days taken and pending only.",)),
    Report(
        "absence", "Unrecorded working days",
        "Working days with no time recorded and no approved leave, for people expected to "
        "clock in.",
        "attendance.read_all",
        (*PERSON, C("date", "Date", "date")),
        _absence, period="last_month", periods=("this_month", "last_month", "custom"),
        max_days=62,
        notes=("The same check as the attendance absence report: today isn't included, and "
               "days before time tracking started aren't checked.",)),
    Report(
        "training", "Mandatory training gaps",
        "People who haven't met a mandatory course, or whose certificate expires soon.",
        "learning.manage",
        (C("course", "Course"), *PERSON, C("state", "Status"), C("due_date", "Due", "date"),
         C("expires_on", "Expires", "date")),
        _training,
        notes=("People who have met every mandatory course aren't listed.",)),
    Report(
        "vacancies", "Open vacancies",
        "Vacancies open now, how long they've been open, and how many applications are at "
        "each stage.",
        "recruitment.manage",
        (C("vacancy", "Vacancy"), C("department", "Department"), C("location", "Location"),
         C("opened_on", "Opened", "date"), C("days_open", "Days open", "integer"),
         C("closes_on", "Closes", "date"), C("applications", "Applications", "integer"),
         *(C(st.value, label(st), "integer") for st in STAGES)),
        _vacancies,
        notes=("Counts only: no candidate names or details.",)),
    Report(
        "reviews", "Review progress",
        "Each review in cycles running during the period: its stage and when each step was "
        "submitted.",
        "performance.manage",
        (C("cycle", "Cycle"), C("employee_number", "Employee number"),
         C("employee", "Employee"), C("department", "Department"), C("reviewer", "Reviewer"),
         C("stage", "Stage"), C("self_submitted", "Self-assessment submitted", "date"),
         C("manager_submitted", "Manager review submitted", "date"),
         C("acknowledged", "Acknowledged", "date")),
        _reviews, period="this_year",
        notes=("Progress only: no ratings, assessments or comments.",)),
]}


def available(permissions: frozenset[str]) -> list[Report]:
    if "reports.run" not in permissions:
        return []
    return [r for r in REPORTS.values() if r.permission in permissions]


def get(key: str) -> Report:
    report = REPORTS.get(key)
    if report is None:
        raise BusinessRuleError(f"Unknown report {key!r}")
    return report


def build(report: Report, ctx: Context) -> list[list]:
    rows = report.build(ctx)
    if len(rows) > MAX_ROWS:
        raise BusinessRuleError(f"This report has more than {MAX_ROWS:,} rows. Choose a shorter "
                                "period or one department.")
    return rows
