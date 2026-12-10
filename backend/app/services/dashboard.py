"""Command Centre aggregates. Every figure is computed from database queries."""

import uuid
from datetime import date, timedelta

from pydantic import BaseModel
from sqlalchemy import and_, func, select, text
from sqlalchemy.orm import Session

from app.models import Approval, Department, Employee, Position
from app.models.enums import ApprovalStatus, EmploymentStatus


class OverviewMetrics(BaseModel):
    headcount: int
    active: int
    onboarding: int
    on_leave: int
    unfilled_positions: int
    pending_approvals: int
    high_risk_pending: int
    hires_last_90_days: int
    exits_last_90_days: int


class TrendPoint(BaseModel):
    month: str  # YYYY-MM
    headcount: int
    hires: int
    exits: int


class DepartmentSlice(BaseModel):
    department: str
    count: int


class TypeSlice(BaseModel):
    employment_type: str
    count: int


class UpcomingEvent(BaseModel):
    kind: str  # "start_date" | "work_anniversary"
    date: date
    employee_id: uuid.UUID
    employee_name: str
    detail: str


class DashboardSummary(BaseModel):
    as_of: date
    overview: OverviewMetrics
    headcount_trend: list[TrendPoint]
    departments: list[DepartmentSlice]
    employment_types: list[TypeSlice]
    upcoming_events: list[UpcomingEvent]


def _not_terminated():
    return Employee.employment_status != EmploymentStatus.TERMINATED


def build_summary(db: Session, org_id: uuid.UUID, today: date | None = None) -> DashboardSummary:
    today = today or date.today()
    in_org = Employee.organisation_id == org_id
    s = Employee.employment_status

    row = db.execute(
        select(
            func.count().filter(s != EmploymentStatus.TERMINATED),
            func.count().filter(s == EmploymentStatus.ACTIVE),
            func.count().filter(s == EmploymentStatus.ONBOARDING),
            func.count().filter(s == EmploymentStatus.ON_LEAVE),
            func.count().filter(and_(Employee.hire_date > today - timedelta(days=90),
                                     Employee.hire_date <= today)),
            func.count().filter(and_(Employee.termination_date > today - timedelta(days=90),
                                     Employee.termination_date <= today)),
        ).where(in_org)
    ).one()

    filled = (
        select(Employee.position_id, func.count().label("n"))
        .where(in_org, _not_terminated(), Employee.position_id.is_not(None))
        .group_by(Employee.position_id).subquery()
    )
    unfilled = db.scalar(
        select(func.coalesce(func.sum(func.greatest(
            Position.budgeted_headcount - func.coalesce(filled.c.n, 0), 0)), 0))
        .outerjoin(filled, filled.c.position_id == Position.id)
        .where(Position.organisation_id == org_id, Position.is_active.is_(True))
    ) or 0

    pending, high_risk = db.execute(
        select(
            func.count(),
            func.count().filter(Approval.risk_level.in_(["high", "critical"])),
        ).where(Approval.organisation_id == org_id, Approval.status == ApprovalStatus.PENDING)
    ).one()

    overview = OverviewMetrics(
        headcount=row[0], active=row[1], onboarding=row[2], on_leave=row[3],
        hires_last_90_days=row[4], exits_last_90_days=row[5],
        unfilled_positions=int(unfilled), pending_approvals=pending, high_risk_pending=high_risk,
    )

    # Month-end headcount for the last 12 months, plus hires/exits within each month.
    trend_rows = db.execute(text(
        """
        WITH months AS (
            SELECT generate_series(date_trunc('month', CAST(:today AS date)) - interval '11 months',
                                   date_trunc('month', CAST(:today AS date)),
                                   interval '1 month')::date AS month_start
        )
        SELECT to_char(m.month_start, 'YYYY-MM') AS month,
               count(e.id) FILTER (
                   WHERE e.hire_date <= LEAST((m.month_start + interval '1 month - 1 day')::date,
                                              CAST(:today AS date))
                     AND (e.termination_date IS NULL
                          OR e.termination_date > LEAST(
                              (m.month_start + interval '1 month - 1 day')::date,
                              CAST(:today AS date)))
               ) AS headcount,
               count(e.id) FILTER (
                   WHERE date_trunc('month', e.hire_date) = m.month_start
                     AND e.hire_date <= CAST(:today AS date)) AS hires,
               count(e.id) FILTER (
                   WHERE date_trunc('month', e.termination_date) = m.month_start
                     AND e.termination_date <= CAST(:today AS date)) AS exits
        FROM months m
        LEFT JOIN employees e ON e.organisation_id = :org
        GROUP BY m.month_start
        ORDER BY m.month_start
        """
    ), {"today": today, "org": org_id}).all()

    dept_rows = db.execute(
        select(func.coalesce(Department.name, "Unassigned"), func.count(Employee.id))
        .select_from(Employee)
        .outerjoin(Department, Department.id == Employee.department_id)
        .where(in_org, _not_terminated())
        .group_by(Department.name)
        .order_by(func.count(Employee.id).desc())
    ).all()

    type_rows = db.execute(
        select(Employee.employment_type, func.count())
        .where(in_org, _not_terminated())
        .group_by(Employee.employment_type).order_by(func.count().desc())
    ).all()

    return DashboardSummary(
        as_of=today,
        overview=overview,
        headcount_trend=[TrendPoint(month=m, headcount=h, hires=hi, exits=ex)
                         for m, h, hi, ex in trend_rows],
        departments=[DepartmentSlice(department=d, count=c) for d, c in dept_rows],
        employment_types=[TypeSlice(employment_type=t.value, count=c) for t, c in type_rows],
        upcoming_events=_upcoming_events(db, org_id, today),
    )


def _upcoming_events(db: Session, org_id: uuid.UUID, today: date,
                     horizon_days: int = 30) -> list[UpcomingEvent]:
    end = today + timedelta(days=horizon_days)
    events: list[UpcomingEvent] = []

    starters = db.scalars(
        select(Employee).where(Employee.organisation_id == org_id, _not_terminated(),
                               Employee.hire_date > today, Employee.hire_date <= end)
    ).unique()
    for e in starters:
        events.append(UpcomingEvent(kind="start_date", date=e.hire_date, employee_id=e.id,
                                    employee_name=e.full_name,
                                    detail=f"Starts as {e.job_title}"))

    # Work anniversaries (whole years) falling within the horizon.
    candidates = db.scalars(
        select(Employee).where(Employee.organisation_id == org_id,
                               Employee.employment_status.in_([EmploymentStatus.ACTIVE,
                                                               EmploymentStatus.ON_LEAVE]),
                               Employee.hire_date < today - timedelta(days=300))
    ).unique()
    for e in candidates:
        for year in (today.year, today.year + 1):
            try:
                anniversary = e.hire_date.replace(year=year)
            except ValueError:  # 29 Feb
                anniversary = date(year, 3, 1)
            years = year - e.hire_date.year
            if today <= anniversary <= end and years >= 1:
                events.append(UpcomingEvent(
                    kind="work_anniversary", date=anniversary, employee_id=e.id,
                    employee_name=e.full_name,
                    detail=f"{years} year{'s' if years != 1 else ''} at the organisation"))
    events.sort(key=lambda ev: (ev.date, ev.employee_name))
    return events[:12]


