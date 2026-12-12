"""Workforce analytics: figures, rule-based insights and the evidence behind them.

What holds throughout:
  * Every figure is a database query or plain arithmetic on query results. No model
    produces, rounds or adjusts a number. The optional AI briefing (services.briefings)
    only describes figures worked out here, and a guardrail withholds it if it states a
    number that isn't among them.
  * Insights come from fixed rules with stated thresholds, never from a model. Each one
    carries the figures it rests on and a sentence saying how they were worked out.
  * Sections follow permissions. Workforce figures need ``analytics.read``; recruitment,
    leave, performance and learning also need the permission that already lets a person
    see that data in its own module (SECTION_PERMISSIONS).
  * Small groups: rates and distributions that describe people's outcomes (turnover,
    tenure, employment types, leave by type, ratings, training compliance) are withheld
    for groups of fewer than MIN_GROUP people, so a breakdown can't single someone out,
    for example sick leave in a three-person team. Plain counts stay.
  * Departments are people's current departments: RayHR doesn't keep department history,
    so someone who moved is counted where they are now.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleError, NotFoundError, PermissionDeniedError
from app.models import (
    Application,
    Course,
    CourseAssignment,
    Department,
    Employee,
    Goal,
    JobRequisition,
    LeaveRequest,
    LeaveType,
    PerformanceCycle,
    PerformanceReview,
    Vacancy,
)
from app.models.enums import (
    AssignmentStatus,
    CycleStatus,
    EmploymentStatus,
    GoalStatus,
    LeaveRequestStatus,
    ReviewStatus,
    VacancyStatus,
)
from app.schemas import analytics as s
from app.services.lifecycle import org_today

MIN_GROUP = 5
PERIODS = (3, 6, 12, 24)
STALE_VACANCY_DAYS = 60
UPCOMING_DAYS = 30
EXPIRY_DAYS = 60
LEAVE_MIN_DAYS = 20  # leave rules stay quiet below this many days: too little to compare
FUNNEL = ("applied", "screening", "interview", "offer", "hired")
TENURE_BANDS = (("Under 1 year", 1), ("1 to 2 years", 2), ("2 to 5 years", 5),
                ("5 to 10 years", 10), ("10 years or more", None))

# The permission each section needs beyond analytics.read (None: nothing more).
SECTION_PERMISSIONS: dict[str, str | None] = {
    "workforce": None,
    "recruitment": "recruitment.manage",
    "leave": "leave.read_all",
    "performance": "performance.manage",
    "learning": "learning.manage",
}


def sections_for(permissions: frozenset[str]) -> list[str]:
    if "analytics.read" not in permissions:
        return []
    return [sec for sec, perm in SECTION_PERMISSIONS.items()
            if perm is None or perm in permissions]


# --- Periods -------------------------------------------------------------------------------

@dataclass(frozen=True)
class Period:
    """The last ``months`` calendar months up to today (the current month so far), and
    the same number of whole months before that, for comparison."""

    months: int
    start: date
    end: date
    previous_start: date
    previous_end: date

    def read(self) -> s.PeriodRead:
        return s.PeriodRead(months=self.months, start=self.start, end=self.end,
                            previous_start=self.previous_start,
                            previous_end=self.previous_end)


def _add_months(first_of_month: date, months: int) -> date:
    y, m = divmod(first_of_month.year * 12 + first_of_month.month - 1 + months, 12)
    return date(y, m + 1, 1)


def period(today: date, months: int) -> Period:
    if months not in PERIODS:
        raise BusinessRuleError(f"The period must be one of {', '.join(map(str, PERIODS))} "
                                "months")
    start = _add_months(today.replace(day=1), -(months - 1))
    previous_start = _add_months(start, -months)
    return Period(months, start, today, previous_start, start - timedelta(days=1))


def _month_keys(first: date, count: int) -> list[str]:
    return [_add_months(first, i).strftime("%Y-%m") for i in range(count)]


def _at(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=UTC)


def _r(x: float, places: int = 1) -> float:
    """Half-up rounding, as people expect (8.25 to 8.3), not Python's half-to-even."""
    return float(Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP))


def _pct(part: float, whole: float) -> float | None:
    return _r(100 * part / whole, 1) if whole else None


def _num(x: float | int) -> str:
    """How a figure is written in insight text: whole numbers plainly, others to 1 dp."""
    x = _r(x)
    return str(int(x)) if x.is_integer() else f"{x:.1f}"


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


# --- Workforce -----------------------------------------------------------------------------

WORKFORCE_SQL = text(
    """
    WITH bounds AS (
        SELECT g::date AS ms,
               LEAST((g + interval '1 month - 1 day')::date, CAST(:today AS date)) AS me
        FROM generate_series(CAST(:first AS date), CAST(:last AS date), interval '1 month') g
    )
    SELECT to_char(b.ms, 'YYYY-MM') AS month, e.department_id,
           count(*) FILTER (WHERE e.hire_date <= b.me
                              AND (e.termination_date IS NULL
                                   OR e.termination_date > b.me)) AS headcount,
           count(*) FILTER (WHERE e.hire_date BETWEEN b.ms AND b.me) AS hires,
           count(*) FILTER (WHERE e.termination_date BETWEEN b.ms AND b.me) AS exits,
           count(*) FILTER (WHERE e.termination_date BETWEEN b.ms AND b.me
                              AND e.termination_date - e.hire_date < 365) AS first_year_exits
    FROM bounds b
    JOIN employees e ON e.organisation_id = :org
     AND (CAST(:dept AS uuid) IS NULL OR e.department_id = CAST(:dept AS uuid))
    GROUP BY b.ms, e.department_id
    """
)


@dataclass
class _Window:
    headcount: int  # at the last month-end in the window (today for the current month)
    hires: int
    exits: int
    first_year_exits: int
    average: float  # mean of the month-end headcounts

    @property
    def turnover(self) -> float | None:
        return _pct(self.exits, self.average) if self.average >= MIN_GROUP else None


def _window(series: dict[str, list[int]], keys: list[str]) -> _Window:
    rows = [series.get(k, [0, 0, 0, 0]) for k in keys]
    return _Window(headcount=rows[-1][0], hires=sum(r[1] for r in rows),
                   exits=sum(r[2] for r in rows), first_year_exits=sum(r[3] for r in rows),
                   average=_r(sum(r[0] for r in rows) / len(rows), 1))


@dataclass
class _WorkforceData:
    read: s.Workforce
    current: _Window
    previous: _Window
    by_department: dict[uuid.UUID | None, _Window]


def _workforce(db: Session, org_id: uuid.UUID, per: Period, dept: uuid.UUID | None,
               names: dict[uuid.UUID, str]) -> _WorkforceData:
    keys = _month_keys(per.previous_start, per.months * 2)
    prev_keys, cur_keys = keys[:per.months], keys[per.months:]
    rows = db.execute(WORKFORCE_SQL, {"org": org_id, "dept": dept, "today": per.end,
                                      "first": per.previous_start,
                                      "last": per.end.replace(day=1)}).all()
    by_dept: dict[uuid.UUID | None, dict[str, list[int]]] = defaultdict(dict)
    org: dict[str, list[int]] = {k: [0, 0, 0, 0] for k in keys}
    for month, dept_id, *values in rows:
        by_dept[dept_id][month] = list(values)
        org[month] = [a + b for a, b in zip(org[month], values, strict=True)]

    cur, prev = _window(org, cur_keys), _window(org, prev_keys)
    start_headcount = org[prev_keys[-1]][0]
    rate = cur.turnover
    summary = s.WorkforceSummary(
        headcount=cur.headcount, headcount_at_start=start_headcount,
        net_change=cur.headcount - start_headcount, hires=cur.hires, exits=cur.exits,
        first_year_exits=cur.first_year_exits, average_headcount=cur.average,
        turnover_rate=rate,
        annualised_turnover_rate=_r(rate * 12 / per.months, 1) if rate is not None else None,
        previous_hires=prev.hires, previous_exits=prev.exits,
        previous_turnover_rate=prev.turnover)

    windows = {d: _window(series, cur_keys) for d, series in by_dept.items()}
    departments = sorted(
        (s.DepartmentWorkforce(
            department_id=d, department=names.get(d, "Unassigned") if d else "Unassigned",
            headcount=w.headcount, hires=w.hires, exits=w.exits, average_headcount=w.average,
            turnover_rate=w.turnover, suppressed=w.average < MIN_GROUP)
         for d, w in windows.items() if w.headcount or w.hires or w.exits),
        key=lambda r: (-r.headcount, r.department))

    current = and_(Employee.organisation_id == org_id, Employee.hire_date <= per.end,
                   or_(Employee.termination_date.is_(None),
                       Employee.termination_date > per.end),
                   *([Employee.department_id == dept] if dept else []))
    tenure = types = None
    if cur.headcount >= MIN_GROUP:
        counts = dict.fromkeys((b for b, _ in TENURE_BANDS), 0)
        for hired in db.scalars(select(Employee.hire_date).where(current)):
            years = (per.end - hired).days / 365.25
            band = next(b for b, upper in TENURE_BANDS if upper is None or years < upper)
            counts[band] += 1
        tenure = [s.CountSlice(label=b, count=c) for b, c in counts.items()]
        types = [s.CountSlice(label=t.value, count=c) for t, c in db.execute(
            select(Employee.employment_type, func.count()).where(current)
            .group_by(Employee.employment_type).order_by(func.count().desc()))]

    trend = [s.TrendPoint(month=k, headcount=org[k][0], hires=org[k][1], exits=org[k][2])
             for k in cur_keys]
    return _WorkforceData(
        read=s.Workforce(summary=summary, trend=trend, departments=departments,
                         tenure=tenure, employment_types=types),
        current=cur, previous=prev, by_department=windows)


# --- Recruitment ---------------------------------------------------------------------------

FUNNEL_SQL = text(
    """
    WITH apps AS (
        SELECT a.id, a.stage, c.source
        FROM applications a
        JOIN candidates c ON c.id = a.candidate_id
        JOIN vacancies v ON v.id = a.vacancy_id
        JOIN job_requisitions r ON r.id = v.requisition_id
        WHERE a.organisation_id = :org AND a.created_at >= :start AND a.created_at < :end
          AND (CAST(:dept AS uuid) IS NULL OR r.department_id = CAST(:dept AS uuid))
    ), reach AS (
        SELECT apps.id, apps.stage, apps.source,
               GREATEST(
                   COALESCE(max(CASE ev.to_stage WHEN 'screening' THEN 1 WHEN 'interview' THEN 2
                                WHEN 'offer' THEN 3 WHEN 'hired' THEN 4 ELSE 0 END), 0),
                   CASE apps.stage WHEN 'screening' THEN 1 WHEN 'interview' THEN 2
                        WHEN 'offer' THEN 3 WHEN 'hired' THEN 4 ELSE 0 END) AS reached
        FROM apps
        LEFT JOIN application_events ev
               ON ev.application_id = apps.id AND ev.kind = 'stage_change'
        GROUP BY apps.id, apps.stage, apps.source
    )
    SELECT stage, source, reached, count(*) FROM reach GROUP BY stage, source, reached
    """
)

TIME_TO_HIRE_SQL = text(
    """
    SELECT percentile_cont(0.5) WITHIN GROUP (
               ORDER BY EXTRACT(EPOCH FROM (ev.recorded_at - a.created_at)) / 86400.0),
           count(*)
    FROM application_events ev
    JOIN applications a ON a.id = ev.application_id
    JOIN vacancies v ON v.id = a.vacancy_id
    JOIN job_requisitions r ON r.id = v.requisition_id
    WHERE ev.organisation_id = :org AND ev.kind = 'stage_change' AND ev.to_stage = 'hired'
      AND ev.recorded_at >= :start AND ev.recorded_at < :end
      AND (CAST(:dept AS uuid) IS NULL OR r.department_id = CAST(:dept AS uuid))
    """
)


@dataclass
class _RecruitmentData:
    read: s.Recruitment
    offers_closed: int
    offers_hired: int
    oldest_days: int


def _time_to_hire(db: Session, org_id: uuid.UUID, dept: uuid.UUID | None,
                  start: date, end: date) -> tuple[float | None, int]:
    median, n = db.execute(TIME_TO_HIRE_SQL, {"org": org_id, "dept": dept, "start": _at(start),
                                              "end": _at(end + timedelta(days=1))}).one()
    return (_r(float(median), 1) if median is not None else None), n


def _recruitment(db: Session, org_id: uuid.UUID, per: Period,
                 dept: uuid.UUID | None) -> _RecruitmentData:
    rows = db.execute(FUNNEL_SQL, {"org": org_id, "dept": dept, "start": _at(per.start),
                                   "end": _at(per.end + timedelta(days=1))}).all()
    total = sum(n for *_, n in rows)
    by_stage: dict[str, int] = defaultdict(int)
    sources: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    reached = [0] * len(FUNNEL)
    offers_closed = 0
    for stage, source, level, n in rows:
        by_stage[stage] += n
        sources[source][0] += n
        if stage == "hired":
            sources[source][1] += n
        for i in range(level + 1):
            reached[i] += n
        if level >= 3 and stage in ("hired", "rejected", "withdrawn"):
            offers_closed += n
    funnel = [s.FunnelStage(stage=st, reached=reached[i],
                            conversion=_pct(reached[i], reached[i - 1]) if i else None)
              for i, st in enumerate(FUNNEL)]

    median, timed = _time_to_hire(db, org_id, dept, per.start, per.end)
    prev_median, prev_timed = _time_to_hire(db, org_id, dept, per.previous_start,
                                            per.previous_end)

    apps = (select(func.count(Application.id)).where(Application.vacancy_id == Vacancy.id)
            .correlate(Vacancy).scalar_subquery())
    vac_rows = db.execute(
        select(Vacancy.id, Vacancy.title, Vacancy.opened_at, Vacancy.created_at,
               Department.name, apps)
        .join(JobRequisition, JobRequisition.id == Vacancy.requisition_id)
        .outerjoin(Department, Department.id == JobRequisition.department_id)
        .where(Vacancy.organisation_id == org_id, Vacancy.status == VacancyStatus.OPEN,
               *([JobRequisition.department_id == dept] if dept else []))).all()
    open_list = sorted(
        (s.OpenVacancy(id=vid, title=title, department=dname,
                       days_open=max(0, (per.end - (opened or created).date()).days),
                       applications=n)
         for vid, title, opened, created, dname, n in vac_rows),
        key=lambda v: -v.days_open)

    read = s.Recruitment(
        applications=total, hires=by_stage["hired"], rejected=by_stage["rejected"],
        withdrawn=by_stage["withdrawn"],
        in_progress=total - by_stage["hired"] - by_stage["rejected"] - by_stage["withdrawn"],
        funnel=funnel,
        sources=sorted((s.SourceRow(source=src, applications=a, hires=h)
                        for src, (a, h) in sources.items()),
                       key=lambda r: (-r.applications, r.source)),
        median_days_to_hire=median, hires_timed=timed,
        previous_median_days_to_hire=prev_median, previous_hires_timed=prev_timed,
        open_vacancies=len(open_list),
        vacancies_open_over_60_days=sum(v.days_open > STALE_VACANCY_DAYS for v in open_list),
        oldest_vacancies=open_list[:5])
    return _RecruitmentData(read, offers_closed, by_stage["hired"],
                            open_list[0].days_open if open_list else 0)


# --- Leave ---------------------------------------------------------------------------------

def _leave(db: Session, org_id: uuid.UUID, per: Period, dept: uuid.UUID | None,
           wf: _WorkforceData, names: dict[uuid.UUID, str]) -> s.Leave:
    in_scope = [LeaveRequest.organisation_id == org_id,
                *([Employee.department_id == dept] if dept else [])]
    approved = [*in_scope, LeaveRequest.status == LeaveRequestStatus.APPROVED]

    def total(start: date, end: date) -> tuple[float, int]:
        days, n = db.execute(
            select(func.coalesce(func.sum(LeaveRequest.days), 0), func.count())
            .join(Employee, Employee.id == LeaveRequest.employee_id)
            .where(*approved, LeaveRequest.start_date.between(start, end))).one()
        return float(days), n

    days, requests = total(per.start, per.end)
    prev_days, _ = total(per.previous_start, per.previous_end)
    upcoming_days, upcoming = total(per.end + timedelta(days=1),
                                    per.end + timedelta(days=UPCOMING_DAYS))
    pending = db.scalar(
        select(func.count()).select_from(LeaveRequest)
        .join(Employee, Employee.id == LeaveRequest.employee_id)
        .where(*in_scope, LeaveRequest.status == LeaveRequestStatus.PENDING)) or 0

    def per_head(d: float, avg: float) -> float | None:
        return _r(d / avg, 1) if avg >= MIN_GROUP else None

    suppressed = wf.current.average < MIN_GROUP
    by_type = by_month = None
    if not suppressed:
        month = func.to_char(LeaveRequest.start_date, "YYYY-MM")
        rows = db.execute(
            select(month, LeaveType.name, LeaveType.colour, func.sum(LeaveRequest.days),
                   func.count())
            .join(LeaveType, LeaveType.id == LeaveRequest.leave_type_id)
            .join(Employee, Employee.id == LeaveRequest.employee_id)
            .where(*approved, LeaveRequest.start_date.between(per.start, per.end))
            .group_by(month, LeaveType.name, LeaveType.colour)).all()
        totals: dict[str, list] = {}
        by_month = []
        for m, name, colour, d, n in sorted(rows, key=lambda r: (r[0], r[1])):
            by_month.append(s.LeaveMonth(month=m, leave_type=name, days=float(d)))
            t = totals.setdefault(name, [colour, 0.0, 0])
            t[1] += float(d)
            t[2] += n
        by_type = sorted((s.LeaveTypeTotal(leave_type=name, colour=c, days=_r(d, 1),
                                           requests=n)
                          for name, (c, d, n) in totals.items()),
                         key=lambda r: (-r.days, r.leave_type))

    dept_days = dict(db.execute(
        select(Employee.department_id, func.sum(LeaveRequest.days))
        .join(Employee, Employee.id == LeaveRequest.employee_id)
        .where(*approved, LeaveRequest.start_date.between(per.start, per.end))
        .group_by(Employee.department_id)).all())
    departments = []
    for d, w in wf.by_department.items():
        if not w.headcount and not dept_days.get(d):
            continue
        small = w.average < MIN_GROUP
        dd = float(dept_days.get(d) or 0)
        departments.append(s.DepartmentLeave(
            department_id=d, department=names.get(d, "Unassigned") if d else "Unassigned",
            days=None if small else _r(dd, 1), days_per_employee=per_head(dd, w.average),
            suppressed=small))
    departments.sort(key=lambda r: (r.suppressed, -(r.days_per_employee or 0), r.department))

    return s.Leave(
        days=_r(days, 1), requests=requests,
        days_per_employee=per_head(days, wf.current.average), previous_days=_r(prev_days, 1),
        previous_days_per_employee=per_head(prev_days, wf.previous.average),
        pending_requests=pending, upcoming_days=_r(upcoming_days, 1),
        upcoming_requests=upcoming, suppressed=suppressed, by_type=by_type,
        by_month=by_month, departments=departments)


# --- Performance ---------------------------------------------------------------------------

def _performance(db: Session, org_id: uuid.UUID, per: Period,
                 dept: uuid.UUID | None) -> s.Performance:
    in_dept = [Employee.department_id == dept] if dept else []
    rating_rows = db.execute(
        select(PerformanceReview.rating, func.count())
        .join(Employee, Employee.id == PerformanceReview.employee_id)
        .where(PerformanceReview.organisation_id == org_id,
               PerformanceReview.rating.is_not(None),
               PerformanceReview.manager_submitted_at >= _at(per.start),
               PerformanceReview.manager_submitted_at < _at(per.end + timedelta(days=1)),
               *in_dept)
        .group_by(PerformanceReview.rating)).all()
    counts = dict(rating_rows)
    n = sum(counts.values())
    distribution = average = None
    if n >= MIN_GROUP:
        distribution = [s.RatingCount(rating=r, count=counts.get(r, 0)) for r in range(1, 6)]
        average = _r(sum(r * c for r, c in counts.items()) / n, 2)

    done = PerformanceReview.status.in_([ReviewStatus.COMPLETED,
                                         ReviewStatus.AWAITING_ACKNOWLEDGEMENT])
    review_join = PerformanceReview.cycle_id == PerformanceCycle.id
    if dept:
        review_join = and_(review_join, PerformanceReview.employee_id.in_(
            select(Employee.id).where(Employee.department_id == dept)))
    cycle_rows = db.execute(
        select(PerformanceCycle.id, PerformanceCycle.name, PerformanceCycle.status,
               PerformanceCycle.ends_on, PerformanceCycle.manager_review_due,
               func.count(PerformanceReview.id), func.count(PerformanceReview.id).filter(done))
        .outerjoin(PerformanceReview, review_join)
        .where(PerformanceCycle.organisation_id == org_id,
               PerformanceCycle.status != CycleStatus.DRAFT,
               PerformanceCycle.starts_on <= per.end, PerformanceCycle.ends_on >= per.start)
        .group_by(PerformanceCycle.id)
        .order_by(PerformanceCycle.ends_on.desc())).all()
    cycles = [s.CycleProgress(id=cid, name=name, status=st.value, ends_on=ends,
                              manager_review_due=due, reviews=total, completed=completed,
                              completion_rate=_pct(completed, total))
              for cid, name, st, ends, due, total, completed in cycle_rows]

    goal_rows = db.execute(
        select(Goal.status, func.count())
        .join(Employee, Employee.id == Goal.employee_id)
        .where(Goal.organisation_id == org_id, Goal.due_date.between(per.start, per.end),
               *in_dept)
        .group_by(Goal.status)).all()
    open_goal = Goal.status.in_([GoalStatus.NOT_STARTED, GoalStatus.ON_TRACK,
                                 GoalStatus.AT_RISK])
    overdue = db.scalar(
        select(func.count()).select_from(Goal)
        .join(Employee, Employee.id == Goal.employee_id)
        .where(Goal.organisation_id == org_id, open_goal, Goal.due_date < per.end,
               Employee.employment_status != EmploymentStatus.TERMINATED, *in_dept)) or 0
    return s.Performance(
        ratings_recorded=n, rating_distribution=distribution, average_rating=average,
        cycles=cycles, goals_due=sum(c for _, c in goal_rows),
        goals_by_status=[s.CountSlice(label=st.value, count=c) for st, c in
                         sorted(goal_rows, key=lambda r: list(GoalStatus).index(r[0]))],
        overdue_goals=overdue)


# --- Learning ------------------------------------------------------------------------------

def _learning(db: Session, org_id: uuid.UUID, per: Period, dept: uuid.UUID | None,
              names: dict[uuid.UUID, str]) -> s.Learning:
    a = CourseAssignment
    staff = [Employee.employment_status != EmploymentStatus.TERMINATED,
             *([Employee.department_id == dept] if dept else [])]
    met = and_(a.status == AssignmentStatus.COMPLETED,
               or_(a.expires_on.is_(None), a.expires_on > per.end))
    # One requirement per person and mandatory course: met if any of their assignments
    # for it is complete and still valid.
    pairs = (select(a.employee_id, a.course_id, Employee.department_id,
                    func.bool_or(met).label("met"))
             .join(Course, Course.id == a.course_id)
             .join(Employee, Employee.id == a.employee_id)
             .where(a.organisation_id == org_id, Course.mandatory.is_(True),
                    Course.is_active.is_(True), a.status != AssignmentStatus.CANCELLED,
                    *staff)
             .group_by(a.employee_id, a.course_id, Employee.department_id).subquery())
    dept_rows = db.execute(
        select(pairs.c.department_id, func.count(), func.count().filter(pairs.c.met))
        .group_by(pairs.c.department_id)).all()
    required = sum(r[1] for r in dept_rows)
    compliant = sum(r[2] for r in dept_rows)
    departments = sorted(
        (s.DepartmentCompliance(
            department_id=d, department=names.get(d, "Unassigned") if d else "Unassigned",
            required=req, compliant=ok,
            compliance_rate=_pct(ok, req) if req >= MIN_GROUP else None,
            suppressed=req < MIN_GROUP)
         for d, req, ok in dept_rows),
        key=lambda r: (r.suppressed, r.compliance_rate or 0, r.department))

    def count(*where) -> int:  # noqa: ANN002
        return db.scalar(select(func.count()).select_from(a)
                         .join(Employee, Employee.id == a.employee_id)
                         .where(a.organisation_id == org_id, *staff, *where)) or 0

    overdue = count(a.status.in_([AssignmentStatus.ASSIGNED, AssignmentStatus.IN_PROGRESS]),
                    a.due_date < per.end)
    expiring = count(a.status == AssignmentStatus.COMPLETED,
                     a.expires_on > per.end,
                     a.expires_on <= per.end + timedelta(days=EXPIRY_DAYS))
    month = func.to_char(a.completed_on, "YYYY-MM")
    done = dict(db.execute(
        select(month, func.count()).join(Employee, Employee.id == a.employee_id)
        .where(a.organisation_id == org_id, a.status == AssignmentStatus.COMPLETED,
               a.completed_on.between(per.start, per.end),
               *([Employee.department_id == dept] if dept else []))
        .group_by(month)).all())
    keys = _month_keys(per.start, per.months)
    return s.Learning(
        mandatory_required=required, mandatory_compliant=compliant,
        compliance_rate=_pct(compliant, required) if required >= MIN_GROUP else None,
        departments=departments, overdue=overdue, expiring_soon=expiring,
        completions=sum(done.values()),
        completions_by_month=[s.CompletionMonth(month=k, completions=done.get(k, 0))
                              for k in keys])


# --- Insights ------------------------------------------------------------------------------

SEVERITY_ORDER = ("concern", "watch", "info")
SECTION_ORDER = tuple(SECTION_PERMISSIONS)


def _ev(label: str, value: float | int | str, unit: str | None = None) -> s.Evidence:
    if isinstance(value, float):
        value = _r(value, 1)
    return s.Evidence(label=label, value=value, unit=unit)


def _insight(section: str, severity: str, title: str, detail: str,
             evidence: list[s.Evidence], basis: str) -> s.Insight:
    return s.Insight(ref="", section=section, severity=severity, title=title, detail=detail,
                     evidence=evidence, basis=basis)


def _workforce_insights(per: Period, wf: _WorkforceData,
                        dept: uuid.UUID | None) -> list[s.Insight]:
    out: list[s.Insight] = []
    m = per.months
    sm = wf.read.summary
    rate, prev = sm.turnover_rate, sm.previous_turnover_rate
    basis = (f"Exits divided by the average month-end headcount. Previous period: "
             f"{per.previous_start:%-d %b %Y} to {per.previous_end:%-d %b %Y}.")
    if rate is not None and prev is not None and sm.exits >= 3 and (
            (prev > 0 and rate >= 1.5 * prev) or (prev == 0 and sm.previous_exits == 0)):
        out.append(_insight(
            "workforce", "watch", "Turnover is up on the previous period",
            f"{sm.exits} {_plural(sm.exits, 'person', 'people')} left in the last {m} months, "
            f"a turnover rate of {_num(rate)}%, against {_num(prev)}% in the {m} months "
            "before.",
            [_ev("Exits", sm.exits), _ev("Turnover rate", rate, "%"),
             _ev("Previous exits", sm.previous_exits), _ev("Previous turnover rate", prev, "%")],
            basis))
    elif rate is not None and prev and sm.previous_exits >= 3 and rate <= 0.5 * prev:
        out.append(_insight(
            "workforce", "info", "Turnover is down on the previous period",
            f"Turnover was {_num(rate)}% in the last {m} months, against {_num(prev)}% in the "
            f"{m} months before.",
            [_ev("Exits", sm.exits), _ev("Turnover rate", rate, "%"),
             _ev("Previous exits", sm.previous_exits), _ev("Previous turnover rate", prev, "%")],
            basis))

    if dept is None and rate:
        hot = sorted((d for d in wf.read.departments
                      if not d.suppressed and d.department_id and d.exits >= 2
                      and d.turnover_rate is not None and d.turnover_rate >= 2 * rate),
                     key=lambda d: -(d.turnover_rate or 0))[:3]
        for d in hot:
            out.append(_insight(
                "workforce", "watch", f"High turnover in {d.department}",
                f"{d.exits} people left {d.department} in the last {m} months, from an "
                f"average of {_num(d.average_headcount)}: a turnover rate of "
                f"{_num(d.turnover_rate)}%, against {_num(rate)}% across the organisation.",
                [_ev("Exits", d.exits), _ev("Average headcount", d.average_headcount),
                 _ev("Department turnover rate", d.turnover_rate, "%"),
                 _ev("Organisation turnover rate", rate, "%")],
                "Exits divided by average month-end headcount, by current department. "
                f"Shown when a department's rate is at least twice the organisation's and "
                f"it has {MIN_GROUP} or more people."))

    if sm.exits >= 3 and sm.first_year_exits * 2 >= sm.exits:
        out.append(_insight(
            "workforce", "watch", "Many leavers were in their first year",
            f"{sm.first_year_exits} of the {sm.exits} people who left in the last {m} months "
            "had been with the organisation for less than a year.",
            [_ev("First-year exits", sm.first_year_exits), _ev("Exits", sm.exits),
             _ev("Share", _pct(sm.first_year_exits, sm.exits) or 0, "%")],
            "Exits where the termination date is less than 365 days after the hire date. "
            "Shown when they are at least half of all exits and there were 3 or more."))

    start = sm.headcount_at_start
    if start >= MIN_GROUP and abs(sm.net_change) * 10 >= start:
        change = _pct(sm.net_change, start) or 0
        grew = sm.net_change > 0
        out.append(_insight(
            "workforce", "info", f"Headcount {'grew' if grew else 'fell'} by {_num(abs(change))}%",
            f"Headcount went from {start} to {sm.headcount} over the last {m} months "
            f"({sm.hires} {_plural(sm.hires, 'hire', 'hires')}, {sm.exits} "
            f"{_plural(sm.exits, 'exit', 'exits')}).",
            [_ev("Headcount at start", start), _ev("Headcount now", sm.headcount),
             _ev("Change", abs(change), "%"), _ev("Hires", sm.hires), _ev("Exits", sm.exits)],
            "Headcount at the end of the month before the period, against today. Shown when "
            "it changed by 10% or more."))
    return out


def _recruitment_insights(per: Period, rec: _RecruitmentData) -> list[s.Insight]:
    out: list[s.Insight] = []
    r = rec.read
    if r.vacancies_open_over_60_days:
        n = r.vacancies_open_over_60_days
        out.append(_insight(
            "recruitment", "watch",
            f"{n} {_plural(n, 'vacancy has', 'vacancies have')} been open over "
            f"{STALE_VACANCY_DAYS} days",
            f"The longest-open vacancy has been open {rec.oldest_days} days.",
            [_ev("Vacancies open over 60 days", n), _ev("Longest open", rec.oldest_days, "days"),
             _ev("Open vacancies", r.open_vacancies)],
            f"Days since each open vacancy was opened. Shown for vacancies open more than "
            f"{STALE_VACANCY_DAYS} days."))
    if rec.offers_closed >= 3 and rec.offers_hired * 10 < rec.offers_closed * 6:
        rate = _pct(rec.offers_hired, rec.offers_closed) or 0
        out.append(_insight(
            "recruitment", "watch", "Many offers didn't end in a hire",
            f"{rec.offers_hired} of the {rec.offers_closed} decided applications that reached "
            f"offer stage ended in a hire ({_num(rate)}%).",
            [_ev("Hired", rec.offers_hired), _ev("Decided after offer", rec.offers_closed),
             _ev("Offer conversion", rate, "%")],
            "Applications made in the period that reached offer stage and have since been "
            "hired, rejected or withdrawn. Shown when fewer than 60% were hired."))
    cur, prev = r.median_days_to_hire, r.previous_median_days_to_hire
    if (cur is not None and prev and r.hires_timed >= 3 and r.previous_hires_timed >= 3
            and cur >= 1.25 * prev):
        out.append(_insight(
            "recruitment", "watch", "Hiring is taking longer",
            f"The median time from application to hire was {_num(cur)} days in the last "
            f"{per.months} months, against {_num(prev)} days in the {per.months} months before.",
            [_ev("Median days to hire", cur, "days"), _ev("Hires timed", r.hires_timed),
             _ev("Previous median days to hire", prev, "days"),
             _ev("Previous hires timed", r.previous_hires_timed)],
            "Days from an application being made to it being moved to hired, for hires in "
            "each period. Shown when the median rose by 25% or more."))
    return out


def _leave_insights(per: Period, lv: s.Leave, dept: uuid.UUID | None) -> list[s.Insight]:
    out: list[s.Insight] = []
    cur, prev = lv.days_per_employee, lv.previous_days_per_employee
    if cur is not None and prev and lv.days >= LEAVE_MIN_DAYS and cur >= 1.25 * prev:
        out.append(_insight(
            "leave", "info", "More leave taken than the previous period",
            f"Approved leave starting in the last {per.months} months came to {_num(cur)} days "
            f"per employee, against {_num(prev)} in the {per.months} months before.",
            [_ev("Days per employee", cur, "days"), _ev("Leave days", lv.days, "days"),
             _ev("Previous days per employee", prev, "days")],
            "Approved leave days, counted in the month the leave starts, divided by average "
            f"month-end headcount. Shown when up by 25% or more, with at least {LEAVE_MIN_DAYS} "
            "days taken."))
    if dept is None and cur and lv.days >= LEAVE_MIN_DAYS:
        high = sorted((d for d in lv.departments
                       if d.department_id and d.days_per_employee is not None
                       and (d.days or 0) >= LEAVE_MIN_DAYS / 2
                       and d.days_per_employee >= 1.5 * cur),
                      key=lambda d: -(d.days_per_employee or 0))[:2]
        for d in high:
            out.append(_insight(
                "leave", "info", f"More leave per person in {d.department}",
                f"{d.department} took {_num(d.days_per_employee or 0)} days of leave per "
                f"employee in the last {per.months} months, against {_num(cur)} across the "
                "organisation.",
                [_ev("Department days per employee", d.days_per_employee or 0, "days"),
                 _ev("Organisation days per employee", cur, "days")],
                "Approved leave days divided by average month-end headcount, by current "
                f"department. Shown at 1.5 times the organisation's rate or more, for "
                f"departments of {MIN_GROUP} or more people with {LEAVE_MIN_DAYS // 2} or more "
                "days taken."))
    return out


def _performance_insights(per: Period, pf: s.Performance) -> list[s.Insight]:
    out: list[s.Insight] = []
    for c in pf.cycles:
        if (c.status == CycleStatus.ACTIVE.value and c.manager_review_due
                and c.manager_review_due < per.end and c.reviews
                and c.completed * 10 < c.reviews * 8):
            out.append(_insight(
                "performance", "watch", f"{c.name}: reviews are behind",
                f"{c.completed} of {c.reviews} reviews were complete after manager reviews "
                f"were due on {c.manager_review_due:%-d %b %Y} ({_num(c.completion_rate or 0)}%).",
                [_ev("Completed reviews", c.completed), _ev("Reviews", c.reviews),
                 _ev("Completion", c.completion_rate or 0, "%"),
                 _ev("Manager reviews due", c.manager_review_due.isoformat())],
                "Reviews in the cycle with a manager rating recorded. Shown when under 80% "
                "after the due date."))
    at_risk = next((g.count for g in pf.goals_by_status if g.label == GoalStatus.AT_RISK.value),
                   0)
    if pf.goals_due >= MIN_GROUP and at_risk * 4 >= pf.goals_due:
        out.append(_insight(
            "performance", "watch", "A quarter or more of goals are at risk",
            f"{at_risk} of the {pf.goals_due} goals due in the last {per.months} months are "
            "marked at risk.",
            [_ev("At risk", at_risk), _ev("Goals due", pf.goals_due),
             _ev("Share", _pct(at_risk, pf.goals_due) or 0, "%")],
            "Goals with a due date in the period, by their current status. Shown when 25% or "
            "more are at risk."))
    return out


def _learning_insights(lr: s.Learning, dept: uuid.UUID | None) -> list[s.Insight]:
    out: list[s.Insight] = []
    rate = lr.compliance_rate
    if rate is not None and rate < 90:
        out.append(_insight(
            "learning", "concern" if rate < 75 else "watch",
            "Mandatory training compliance is below 90%",
            f"{lr.mandatory_compliant} of {lr.mandatory_required} mandatory course requirements "
            f"are met ({_num(rate)}%).",
            [_ev("Met", lr.mandatory_compliant), _ev("Required", lr.mandatory_required),
             _ev("Compliance", rate, "%")],
            "Each current employee and assigned mandatory course counts once; it is met when "
            "an assignment is complete and hasn't expired."))
    if dept is None and rate is not None:
        low = [d for d in lr.departments
               if d.department_id and d.compliance_rate is not None
               and d.compliance_rate <= rate - 15][:2]
        for d in low:
            out.append(_insight(
                "learning", "watch", f"Training compliance is low in {d.department}",
                f"{d.compliant} of {d.required} mandatory requirements are met in "
                f"{d.department} ({_num(d.compliance_rate or 0)}%), against {_num(rate)}% "
                "across the organisation.",
                [_ev("Met", d.compliant), _ev("Required", d.required),
                 _ev("Department compliance", d.compliance_rate or 0, "%"),
                 _ev("Organisation compliance", rate, "%")],
                "Mandatory requirements met, by current department. Shown when 15 points or "
                f"more below the organisation, for {MIN_GROUP} or more requirements."))
    if lr.overdue:
        out.append(_insight(
            "learning", "watch",
            f"{lr.overdue} training {_plural(lr.overdue, 'assignment is', 'assignments are')} "
            "overdue",
            "Assigned or in-progress training whose due date has passed.",
            [_ev("Overdue", lr.overdue)],
            "Assignments not yet complete with a due date before today, for current employees."))
    if lr.expiring_soon:
        out.append(_insight(
            "learning", "info",
            f"{lr.expiring_soon} {_plural(lr.expiring_soon, 'certification expires', 'certifications expire')} "  # noqa: E501
            f"within {EXPIRY_DAYS} days",
            "Completed training that will need renewing soon.",
            [_ev("Expiring", lr.expiring_soon), _ev("Window", EXPIRY_DAYS, "days")],
            f"Completed assignments with an expiry date in the next {EXPIRY_DAYS} days."))
    return out


def _numbered(insights: list[s.Insight]) -> list[s.Insight]:
    ordered = sorted(insights, key=lambda i: (SEVERITY_ORDER.index(i.severity),
                                              SECTION_ORDER.index(i.section)))
    return [i.model_copy(update={"ref": f"I{n}"}) for n, i in enumerate(ordered, 1)]


# --- Entry point ---------------------------------------------------------------------------

def department_ref(db: Session, org_id: uuid.UUID,
                   department_id: uuid.UUID | None) -> s.DepartmentRef | None:
    if department_id is None:
        return None
    d = db.scalar(select(Department).where(Department.organisation_id == org_id,
                                           Department.id == department_id))
    if d is None:
        raise NotFoundError("Department not found")
    return s.DepartmentRef(id=d.id, name=d.name)


def build(db: Session, org_id: uuid.UUID, permissions: frozenset[str], *, months: int = 12,
          department_id: uuid.UUID | None = None, today: date | None = None) -> s.Analytics:
    sections = sections_for(permissions)
    if not sections:
        raise PermissionDeniedError("You don't have access to workforce analytics")
    today = today or org_today(db, org_id)
    per = period(today, months)
    dept = department_ref(db, org_id, department_id)
    dept_id = dept.id if dept else None
    names = dict(db.execute(select(Department.id, Department.name)
                            .where(Department.organisation_id == org_id)).all())

    wf = _workforce(db, org_id, per, dept_id, names)
    insights = _workforce_insights(per, wf, dept_id)
    rec = lv = pf = lr = None
    if "recruitment" in sections:
        data = _recruitment(db, org_id, per, dept_id)
        rec = data.read
        insights += _recruitment_insights(per, data)
    if "leave" in sections:
        lv = _leave(db, org_id, per, dept_id, wf, names)
        insights += _leave_insights(per, lv, dept_id)
    if "performance" in sections:
        pf = _performance(db, org_id, per, dept_id)
        insights += _performance_insights(per, pf)
    if "learning" in sections:
        lr = _learning(db, org_id, per, dept_id, names)
        insights += _learning_insights(lr, dept_id)

    return s.Analytics(as_of=today, period=per.read(), department=dept, min_group=MIN_GROUP,
                       sections=sections, workforce=wf.read, recruitment=rec, leave=lv,
                       performance=pf, learning=lr, insights=_numbered(insights))
