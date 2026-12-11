"""Leave management: deterministic calculations and request lifecycle.

Every number here comes from rules, never from a model:
  * working days  = weekdays in [start, end] minus the organisation's public holidays
                    (0.5 for a half day)
  * entitlement   = annual entitlement pro-rated by calendar days employed in the year,
                    rounded to the nearest half day
  * accrued       = for "upfront" types, the entitlement; for "monthly" types, the share
                    of the year employed up to the end of the current month (or, when
                    booking, the month the leave starts), rounded to the nearest half day
  * available     = accrued + adjustments - taken (approved) - pending
  * carry-over    = once a year a scheduled job moves min(unused, cap) days into the new
                    year as a pair of adjustments; carried days not used by the type's
                    deadline expire (days taken count against carried days first)
Balances are computed on demand from these records, so they cannot drift.
"""

import uuid
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.approvals.service import cancel_approval, create_approval, register_decision_handler
from app.automation.catalogue import fmt_date
from app.automation.events import emit
from app.core.errors import BusinessRuleError, ConflictError, NotFoundError, PermissionDeniedError
from app.models import (
    Approval,
    Employee,
    LeaveAdjustment,
    LeaveRequest,
    LeaveType,
    PublicHoliday,
    User,
)
from app.models.enums import (
    ApprovalStatus,
    EmploymentStatus,
    LeaveAccrual,
    LeaveAdjustmentKind,
    LeaveRequestStatus,
    RiskLevel,
)
from app.schemas.leave import (
    AdjustmentCreate,
    HolidayCreate,
    LeaveBalance,
    LeaveRequestCreate,
    LeaveTypeCreate,
    LeaveTypeMini,
    LeaveTypeUpdate,
)
from app.services import audit
from app.services.audit import Actor
from app.services.people import get_employee

LEAVE_APPROVAL = "leave_request"
ACTIVE_STATUSES = (LeaveRequestStatus.PENDING, LeaveRequestStatus.APPROVED)
HALF = Decimal("0.5")


# --- Pure calculations (unit-tested without a database) ---------------------------------

def working_dates(start: date, end: date, holidays: set[date]) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5 and d not in holidays:
            out.append(d)
        d += timedelta(days=1)
    return out


def working_days(start: date, end: date, holidays: set[date], half_day: bool = False) -> Decimal:
    n = len(working_dates(start, end, holidays))
    if half_day:
        return HALF if n else Decimal(0)
    return Decimal(n)


def round_half(value: Decimal) -> Decimal:
    return (value * 2).quantize(Decimal(1), rounding=ROUND_HALF_UP) / 2


def prorated_entitlement(annual: Decimal, year: int, hire: date,
                         termination: date | None) -> Decimal:
    year_start, year_end = date(year, 1, 1), date(year, 12, 31)
    start = max(hire, year_start)
    end = min(termination or year_end, year_end)
    if end < start:
        return Decimal(0)
    employed = (end - start).days + 1
    total = (year_end - year_start).days + 1
    return round_half(Decimal(annual) * employed / total)


def end_of_month(d: date) -> date:
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def accrued_entitlement(annual: Decimal, year: int, hire: date, termination: date | None,
                        accrual: LeaveAccrual, through: date) -> Decimal:
    """Entitlement earned for `year` by the end of `through`'s month (monthly accrual), or
    the whole pro-rated entitlement (upfront)."""
    if accrual == LeaveAccrual.UPFRONT:
        return prorated_entitlement(annual, year, hire, termination)
    year_start, year_end = date(year, 1, 1), date(year, 12, 31)
    if through < year_start:
        return Decimal(0)
    cutoff = min(end_of_month(through), year_end)
    start = max(hire, year_start)
    end = min(termination or year_end, cutoff)
    if end < start:
        return Decimal(0)
    total = (year_end - year_start).days + 1
    return round_half(Decimal(annual) * ((end - start).days + 1) / total)


def balance_date(year: int, today: date | None = None) -> date:
    """The date a displayed balance for `year` is counted to: today, kept within the year."""
    today = today or date.today()
    return min(max(today, date(year, 1, 1)), date(year, 12, 31))


# --- Queries ---------------------------------------------------------------------------

def _holidays(db: Session, org_id: uuid.UUID, start: date, end: date) -> list[PublicHoliday]:
    return list(db.scalars(select(PublicHoliday).where(
        PublicHoliday.organisation_id == org_id,
        PublicHoliday.holiday_date >= start, PublicHoliday.holiday_date <= end,
    ).order_by(PublicHoliday.holiday_date)))


def get_type(db: Session, org_id: uuid.UUID, type_id: uuid.UUID) -> LeaveType:
    lt = db.scalar(select(LeaveType).where(LeaveType.id == type_id,
                                           LeaveType.organisation_id == org_id))
    if not lt:
        raise NotFoundError("Leave type not found")
    return lt


def _sum_days(db: Session, *where) -> Decimal:
    return Decimal(db.scalar(select(func.coalesce(func.sum(LeaveRequest.days), 0)).where(*where)))


def compute_balance(db: Session, emp: Employee, lt: LeaveType, year: int,
                    exclude_request: uuid.UUID | None = None,
                    through: date | None = None) -> LeaveBalance:
    base = [LeaveRequest.employee_id == emp.id, LeaveRequest.leave_type_id == lt.id,
            func.extract("year", LeaveRequest.start_date) == year]
    if exclude_request:
        base.append(LeaveRequest.id != exclude_request)
    taken = _sum_days(db, *base, LeaveRequest.status == LeaveRequestStatus.APPROVED)
    pending = _sum_days(db, *base, LeaveRequest.status == LeaveRequestStatus.PENDING)
    adjustments = Decimal(db.scalar(select(func.coalesce(func.sum(LeaveAdjustment.days), 0))
                                    .where(LeaveAdjustment.employee_id == emp.id,
                                           LeaveAdjustment.leave_type_id == lt.id,
                                           LeaveAdjustment.year == year)))
    entitlement = accrued = available = None
    if lt.tracks_balance:
        annual = Decimal(lt.annual_entitlement_days)
        entitlement = prorated_entitlement(annual, year, emp.hire_date, emp.termination_date)
        accrued = accrued_entitlement(annual, year, emp.hire_date, emp.termination_date,
                                      lt.accrual, through or balance_date(year))
        available = accrued + adjustments - taken - pending
    return LeaveBalance(
        leave_type=LeaveTypeMini.model_validate(lt), year=year, tracks_balance=lt.tracks_balance,
        accrual=lt.accrual,
        entitlement=float(entitlement) if entitlement is not None else None,
        accrued=float(accrued) if accrued is not None else None,
        adjustments=float(adjustments), taken=float(taken), pending=float(pending),
        available=float(available) if available is not None else None,
    )


def balances_for(db: Session, org_id: uuid.UUID, employee_id: uuid.UUID,
                 year: int) -> list[LeaveBalance]:
    emp = get_employee(db, org_id, employee_id)
    types = db.scalars(select(LeaveType).where(LeaveType.organisation_id == org_id,
                                               LeaveType.is_active).order_by(LeaveType.name))
    return [compute_balance(db, emp, lt, year) for lt in types]


def _approver_user(db: Session, emp: Employee) -> User | None:
    if not emp.manager_id:
        return None
    return db.scalar(select(User).where(User.employee_id == emp.manager_id, User.is_active))


# --- Access scope ------------------------------------------------------------------------

def caller_employee_id(db: Session, actor: Actor) -> uuid.UUID | None:
    return db.scalar(select(User.employee_id).where(User.id == actor.id))


def visible_employee_filter(db: Session, actor: Actor, permissions: frozenset[str]):
    """None = everything visible; otherwise a SQL condition on LeaveRequest."""
    if "leave.read_all" in permissions:
        return None
    me = caller_employee_id(db, actor)
    if me is None:
        return LeaveRequest.id.is_(None)  # sees nothing
    reports = select(Employee.id).where(Employee.manager_id == me)
    return or_(LeaveRequest.employee_id == me, LeaveRequest.employee_id.in_(reports))


def can_view_employee(db: Session, actor: Actor, permissions: frozenset[str],
                      employee_id: uuid.UUID) -> bool:
    if "leave.read_all" in permissions:
        return True
    me = caller_employee_id(db, actor)
    if me is None:
        return False
    if me == employee_id:
        return True
    return db.scalar(select(Employee.manager_id).where(Employee.id == employee_id)) == me


# --- Requests ----------------------------------------------------------------------------

def _resolve_employee(db: Session, actor: Actor, permissions: frozenset[str],
                      employee_id: uuid.UUID | None) -> Employee:
    me = caller_employee_id(db, actor)
    target = employee_id or me
    if target is None:
        raise BusinessRuleError("Your account is not linked to an employee record")
    if target != me and "leave.manage" not in permissions:
        raise PermissionDeniedError("Requesting leave for someone else requires leave.manage")
    if target == me and "leave.request" not in permissions and "leave.manage" not in permissions:
        raise PermissionDeniedError("Missing permission: leave.request")
    return get_employee(db, actor.organisation_id, target)


def preview(db: Session, actor: Actor, permissions: frozenset[str],
            data: LeaveRequestCreate) -> dict:
    emp = _resolve_employee(db, actor, permissions, data.employee_id)
    lt = get_type(db, actor.organisation_id, data.leave_type_id)
    hols = _holidays(db, actor.organisation_id, data.start_date, data.end_date)
    hol_dates = {h.holiday_date for h in hols}
    days = working_days(data.start_date, data.end_date, hol_dates, data.half_day)
    dates = working_dates(data.start_date, data.end_date, hol_dates)
    problems = _problems(db, emp, lt, data, days)
    bal = compute_balance(db, emp, lt, data.start_date.year, through=data.start_date)
    after = None if bal.available is None else float(Decimal(str(bal.available)) - days)
    approver = _approver_user(db, emp) if lt.requires_approval else None
    return {
        "days": float(days), "working_dates": dates[:1] if data.half_day else dates,
        "excluded_holidays": [h for h in hols if h.holiday_date.weekday() < 5],
        "balance_before": bal.available,
        "balance_after": after,
        "approver": approver, "requires_approval": lt.requires_approval, "problems": problems,
    }


def _problems(db: Session, emp: Employee, lt: LeaveType, data: LeaveRequestCreate,
              days: Decimal) -> list[str]:
    problems = []
    if emp.employment_status == EmploymentStatus.TERMINATED:
        problems.append("Employment has ended")
    if not lt.is_active:
        problems.append(f"{lt.name} is no longer available")
    if days <= 0:
        problems.append("The selected dates contain no working days")
    if data.start_date < emp.hire_date or (emp.termination_date and
                                           data.end_date > emp.termination_date):
        problems.append("Dates fall outside the employment period")
    today = date.today()
    if not (today.year - 1 <= data.start_date.year <= today.year + 1):
        problems.append("Requests are limited to last, this and next calendar year")
    overlap = db.scalar(select(func.count()).select_from(LeaveRequest).where(
        LeaveRequest.employee_id == emp.id, LeaveRequest.status.in_(ACTIVE_STATUSES),
        LeaveRequest.start_date <= data.end_date, LeaveRequest.end_date >= data.start_date))
    if overlap:
        problems.append("Overlaps an existing pending or approved request")
    if lt.tracks_balance and days > 0:
        bal = compute_balance(db, emp, lt, data.start_date.year, through=data.start_date)
        if bal.available is not None and Decimal(str(bal.available)) < days:
            problems.append(f"Insufficient {lt.name} balance: {bal.available:g} day(s) "
                            f"available, {days:g} requested")
    return problems


def submit_request(db: Session, actor: Actor, permissions: frozenset[str],
                   data: LeaveRequestCreate) -> LeaveRequest:
    emp = _resolve_employee(db, actor, permissions, data.employee_id)
    # Serialise submissions per employee so concurrent requests cannot overdraw a balance.
    db.execute(select(Employee.id).where(Employee.id == emp.id).with_for_update())
    lt = get_type(db, actor.organisation_id, data.leave_type_id)
    hol_dates = {h.holiday_date for h in _holidays(db, actor.organisation_id,
                                                   data.start_date, data.end_date)}
    days = working_days(data.start_date, data.end_date, hol_dates, data.half_day)
    problems = _problems(db, emp, lt, data, days)
    if problems:
        raise BusinessRuleError("; ".join(problems))

    req = LeaveRequest(
        organisation_id=actor.organisation_id, employee_id=emp.id, leave_type_id=lt.id,
        start_date=data.start_date, end_date=data.end_date, half_day=data.half_day, days=days,
        reason=data.reason, requested_by_user_id=actor.id,
        status=LeaveRequestStatus.PENDING if lt.requires_approval else LeaveRequestStatus.APPROVED,
    )
    db.add(req)
    db.flush()
    period = (f"{data.start_date:%d %b}" if data.start_date == data.end_date
              else f"{data.start_date:%d %b} – {data.end_date:%d %b %Y}")
    if lt.requires_approval:
        approver = _approver_user(db, emp)
        if approver and approver.id == actor.id:
            approver = None  # a manager booking their report's leave: route to HR instead
        approval = create_approval(
            db, actor, approval_type=LEAVE_APPROVAL,
            title=f"{lt.name}: {emp.full_name}, {period} ({days:g} day{'s' if days != 1 else ''})",
            description=data.reason, risk_level=RiskLevel.LOW, subject_type="leave_request",
            subject_id=req.id, assignee_user_id=approver.id if approver else None,
            # Without a manager account, only HR (leave.manage) may decide.
            required_permission="approvals.decide" if approver else "leave.manage",
            payload={"employee_id": str(emp.id), "days": float(days)},
        )
        req.approval_id = approval.id
    audit.record(db, actor, action="leave.requested", category="leave",
                 entity_type="leave_request", entity_id=req.id,
                 summary=f"{lt.name} requested for {emp.full_name}, {period} ({days:g} days)"
                         + ("" if lt.requires_approval else " — auto-approved by policy"))
    emit(db, actor, "leave.requested", employee=emp, subject_type="leave_request",
         subject_id=req.id, extra=_leave_fields(req, lt) | {"leave.status": req.status.value})
    if req.status == LeaveRequestStatus.APPROVED:
        emit(db, actor, "leave.approved", employee=emp, subject_type="leave_request",
             subject_id=req.id, extra=_leave_fields(req, lt))
    db.commit()
    db.refresh(req)
    return req


@register_decision_handler(LEAVE_APPROVAL)
def _apply_leave_decision(db: Session, approval: Approval, actor: Actor) -> None:
    req = db.scalar(select(LeaveRequest).where(LeaveRequest.id == approval.subject_id)
                    .with_for_update(of=LeaveRequest))
    if not req or req.status != LeaveRequestStatus.PENDING:
        raise BusinessRuleError("This leave request is no longer pending")
    if approval.status == ApprovalStatus.APPROVED:
        lt, emp = req.leave_type, req.employee
        if emp.employment_status == EmploymentStatus.TERMINATED:
            raise BusinessRuleError("Employment has ended; the request cannot be approved")
        if lt.tracks_balance:
            bal = compute_balance(db, emp, lt, req.start_date.year, exclude_request=req.id,
                                  through=req.start_date)
            if bal.available is not None and Decimal(str(bal.available)) < req.days:
                raise BusinessRuleError(
                    f"Balance is now insufficient ({bal.available:g} available)")
        req.status = LeaveRequestStatus.APPROVED
    else:
        req.status = LeaveRequestStatus.REJECTED
    req.decision_note = approval.decision_note
    emit(db, actor, f"leave.{req.status.value}", employee=req.employee,
         subject_type="leave_request", subject_id=req.id,
         extra=_leave_fields(req, req.leave_type))


def _leave_fields(req: LeaveRequest, lt: LeaveType) -> dict[str, str]:
    return {"leave.type": lt.name, "leave.start_date": fmt_date(req.start_date),
            "leave.end_date": fmt_date(req.end_date), "leave.days": f"{float(req.days):g}"}


def list_requests(db: Session, actor: Actor, permissions: frozenset[str], *,
                  status: LeaveRequestStatus | None, employee_id: uuid.UUID | None,
                  year: int | None, page: int, page_size: int) -> tuple[list, int]:
    stmt = select(LeaveRequest).where(LeaveRequest.organisation_id == actor.organisation_id)
    scope = visible_employee_filter(db, actor, permissions)
    if scope is not None:
        stmt = stmt.where(scope)
    if status:
        stmt = stmt.where(LeaveRequest.status == status)
    if employee_id:
        stmt = stmt.where(LeaveRequest.employee_id == employee_id)
    if year:
        stmt = stmt.where(func.extract("year", LeaveRequest.start_date) == year)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    stmt = (stmt.order_by(LeaveRequest.start_date.desc(), LeaveRequest.created_at.desc())
            .offset((page - 1) * page_size).limit(page_size))
    return list(db.scalars(stmt).unique()), total


def can_cancel(req: LeaveRequest, my_employee_id: uuid.UUID | None,
               permissions: frozenset[str]) -> bool:
    mine = req.employee_id == my_employee_id or "leave.manage" in permissions
    if not mine:
        return False
    if req.status == LeaveRequestStatus.PENDING:
        return True
    return req.status == LeaveRequestStatus.APPROVED and req.start_date > date.today()


def cancel_request(db: Session, actor: Actor, permissions: frozenset[str],
                   request_id: uuid.UUID) -> LeaveRequest:
    req = db.scalar(select(LeaveRequest).where(LeaveRequest.id == request_id,
                                               LeaveRequest.organisation_id ==
                                               actor.organisation_id))
    if not req or not can_view_employee(db, actor, permissions, req.employee_id):
        raise NotFoundError("Leave request not found")
    if not can_cancel(req, caller_employee_id(db, actor), permissions):
        raise BusinessRuleError("Only pending or future approved leave can be cancelled, "
                                "by the employee or HR")
    _cancel(db, actor, req, "Cancelled by " + actor.label)
    db.commit()
    db.refresh(req)
    return req


def _cancel(db: Session, actor: Actor, req: LeaveRequest, note: str) -> None:
    req.status = LeaveRequestStatus.CANCELLED
    req.decision_note = note
    if req.approval_id:
        approval = db.get(Approval, req.approval_id)
        if approval:
            cancel_approval(db, actor, approval, note)
    audit.record(db, actor, action="leave.cancelled", category="leave",
                 entity_type="leave_request", entity_id=req.id,
                 summary=f"Cancelled {req.leave_type.name} for {req.employee.full_name} "
                         f"({req.days:g} days)")


def cancel_leave_after(db: Session, actor: Actor, emp: Employee, last_day: date) -> int:
    reqs = list(db.scalars(select(LeaveRequest).where(
        LeaveRequest.employee_id == emp.id, LeaveRequest.status.in_(ACTIVE_STATUSES),
        LeaveRequest.end_date > last_day)).unique())
    for r in reqs:
        _cancel(db, actor, r, "Cancelled: employment ended")
    return len(reqs)


# --- Configuration -----------------------------------------------------------------------

def list_types(db: Session, org_id: uuid.UUID, include_inactive: bool = False) -> list:
    stmt = select(LeaveType).where(LeaveType.organisation_id == org_id)
    if not include_inactive:
        stmt = stmt.where(LeaveType.is_active)
    return list(db.scalars(stmt.order_by(LeaveType.name)))


def _check_balance_rules(lt: LeaveType) -> None:
    if not lt.tracks_balance and (lt.accrual != LeaveAccrual.UPFRONT
                                  or Decimal(lt.carry_over_max_days or 0) > 0):
        raise BusinessRuleError("Accrual and carry-over only apply to types that track a balance")
    if lt.carry_over_expiry_month and not Decimal(lt.carry_over_max_days or 0):
        raise BusinessRuleError("Set how many days carry over before choosing when they expire")


def create_type(db: Session, actor: Actor, data: LeaveTypeCreate) -> LeaveType:
    lt = LeaveType(organisation_id=actor.organisation_id, **data.model_dump())
    _check_balance_rules(lt)
    db.add(lt)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("A leave type with this code already exists") from exc
    audit.record(db, actor, action="leave.type_created", category="leave",
                 entity_type="leave_type", entity_id=lt.id,
                 summary=f"Created leave type {lt.name} ({lt.annual_entitlement_days:g} days/yr)")
    db.commit()
    db.refresh(lt)
    return lt


def update_type(db: Session, actor: Actor, type_id: uuid.UUID,
                data: LeaveTypeUpdate) -> LeaveType:
    lt = get_type(db, actor.organisation_id, type_id)
    changes = {}
    for f in data.model_fields_set:
        new = getattr(data, f)
        if new is None and f in ("name", "annual_entitlement_days", "requires_approval",
                                 "is_active", "accrual", "carry_over_max_days"):
            raise BusinessRuleError(f"{f} cannot be cleared")
        if getattr(lt, f) != new:
            changes[f] = {"from": str(getattr(lt, f)), "to": str(new)}
            setattr(lt, f, new)
    _check_balance_rules(lt)
    if changes:
        audit.record(db, actor, action="leave.type_updated", category="leave",
                     entity_type="leave_type", entity_id=lt.id,
                     summary=f"Updated leave type {lt.name}", details={"changes": changes})
        db.commit()
        db.refresh(lt)
    return lt


def list_holidays(db: Session, org_id: uuid.UUID, year: int) -> list:
    return _holidays(db, org_id, date(year, 1, 1), date(year, 12, 31))


def add_holiday(db: Session, actor: Actor, data: HolidayCreate) -> PublicHoliday:
    h = PublicHoliday(organisation_id=actor.organisation_id, **data.model_dump())
    db.add(h)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("A holiday already exists on this date") from exc
    audit.record(db, actor, action="leave.holiday_added", category="leave",
                 entity_type="public_holiday", entity_id=h.id,
                 summary=f"Added public holiday {h.name} ({h.holiday_date:%d %b %Y})")
    db.commit()
    return h


def delete_holiday(db: Session, actor: Actor, holiday_id: uuid.UUID) -> None:
    h = db.scalar(select(PublicHoliday).where(PublicHoliday.id == holiday_id,
                                              PublicHoliday.organisation_id ==
                                              actor.organisation_id))
    if not h:
        raise NotFoundError("Holiday not found")
    db.delete(h)
    audit.record(db, actor, action="leave.holiday_removed", category="leave",
                 entity_type="public_holiday", entity_id=holiday_id,
                 summary=f"Removed public holiday {h.name} ({h.holiday_date:%d %b %Y}). "
                         "Existing requests keep their recorded day counts.")
    db.commit()


def add_adjustment(db: Session, actor: Actor, data: AdjustmentCreate) -> LeaveAdjustment:
    emp = get_employee(db, actor.organisation_id, data.employee_id)
    lt = get_type(db, actor.organisation_id, data.leave_type_id)
    if not lt.tracks_balance:
        raise BusinessRuleError(f"{lt.name} does not track a balance")
    adj = LeaveAdjustment(organisation_id=actor.organisation_id, employee_id=emp.id,
                          leave_type_id=lt.id, year=data.year, days=Decimal(str(data.days)),
                          reason=data.reason, created_by_label=actor.label)
    db.add(adj)
    db.flush()
    audit.record(db, actor, action="leave.balance_adjusted", category="leave",
                 entity_type="employee", entity_id=emp.id,
                 summary=f"Adjusted {lt.name} {data.year} for {emp.full_name} by "
                         f"{data.days:+g} days: {data.reason}")
    db.commit()
    return adj


def list_adjustments(db: Session, org_id: uuid.UUID, employee_id: uuid.UUID,
                     year: int) -> list:
    return list(db.scalars(select(LeaveAdjustment).where(
        LeaveAdjustment.organisation_id == org_id, LeaveAdjustment.employee_id == employee_id,
        LeaveAdjustment.year == year).order_by(LeaveAdjustment.created_at.desc())))


# --- Year end (run by the scheduled jobs in app.automation.jobs) -------------------------

def _has_adjustment(db: Session, emp_id: uuid.UUID, lt_id: uuid.UUID, year: int,
                    kind: LeaveAdjustmentKind) -> bool:
    return bool(db.scalar(select(func.count()).select_from(LeaveAdjustment).where(
        LeaveAdjustment.employee_id == emp_id, LeaveAdjustment.leave_type_id == lt_id,
        LeaveAdjustment.year == year, LeaveAdjustment.kind == kind)))


def carry_over(db: Session, actor: Actor, from_year: int) -> dict:
    """Move unused days of `from_year` into the next year, up to each type's cap. Pending
    requests count as used. Idempotent: an employee and type are carried at most once."""
    org_id = actor.organisation_id
    to_year = from_year + 1
    year_end = date(from_year, 12, 31)
    types = list(db.scalars(select(LeaveType).where(
        LeaveType.organisation_id == org_id, LeaveType.is_active, LeaveType.tracks_balance,
        LeaveType.carry_over_max_days > 0)))
    emps = list(db.scalars(select(Employee).where(
        Employee.organisation_id == org_id, Employee.hire_date <= year_end,
        or_(Employee.termination_date.is_(None), Employee.termination_date > year_end))))
    carried: dict[str, float] = {}
    people = 0
    for lt in types:
        cap = Decimal(lt.carry_over_max_days)
        total = Decimal(0)
        for emp in emps:
            if _has_adjustment(db, emp.id, lt.id, to_year, LeaveAdjustmentKind.CARRY_OVER_IN):
                continue
            bal = compute_balance(db, emp, lt, from_year, through=year_end)
            days = min(Decimal(str(bal.available or 0)), cap)
            if days <= 0:
                continue
            db.add_all([
                LeaveAdjustment(organisation_id=org_id, employee_id=emp.id, leave_type_id=lt.id,
                                year=to_year, days=days, kind=LeaveAdjustmentKind.CARRY_OVER_IN,
                                reason=f"Carried over from {from_year}: {bal.available:g} unused, "
                                       f"up to {cap:g} carried",
                                created_by_label=actor.label),
                LeaveAdjustment(organisation_id=org_id, employee_id=emp.id, leave_type_id=lt.id,
                                year=from_year, days=-days,
                                kind=LeaveAdjustmentKind.CARRY_OVER_OUT,
                                reason=f"Carried into {to_year}", created_by_label=actor.label),
            ])
            total += days
            people += 1
        if total:
            carried[lt.name] = float(total)
    if carried:
        audit.record(db, actor, action="leave.carried_over", category="leave",
                     summary=f"Carried unused {from_year} leave into {to_year}: " + ", ".join(
                         f"{name} {days:g} days" for name, days in carried.items()),
                     details={"from_year": from_year, "carried": carried})
    db.commit()
    return {"types": len(types), "adjustments": people, "carried_days": carried}


def expire_carry_over(db: Session, actor: Actor, year: int, month: int) -> dict:
    """Carried days of `year` for types whose deadline is the end of `month` that were not
    used by then expire. Days taken (or requested) by the deadline use carried days first."""
    org_id = actor.organisation_id
    deadline = end_of_month(date(year, month, 1))
    types = list(db.scalars(select(LeaveType).where(
        LeaveType.organisation_id == org_id, LeaveType.carry_over_expiry_month == month)))
    expired: dict[str, float] = {}
    for lt in types:
        total = Decimal(0)
        for adj in db.scalars(select(LeaveAdjustment).where(
                LeaveAdjustment.leave_type_id == lt.id, LeaveAdjustment.year == year,
                LeaveAdjustment.kind == LeaveAdjustmentKind.CARRY_OVER_IN)).all():
            if _has_adjustment(db, adj.employee_id, lt.id, year,
                               LeaveAdjustmentKind.CARRY_OVER_EXPIRED):
                continue
            used = _sum_days(db, LeaveRequest.employee_id == adj.employee_id,
                             LeaveRequest.leave_type_id == lt.id,
                             LeaveRequest.status.in_(ACTIVE_STATUSES),
                             LeaveRequest.start_date >= date(year, 1, 1),
                             LeaveRequest.start_date <= deadline)
            unused = Decimal(adj.days) - used
            if unused <= 0:
                continue
            db.add(LeaveAdjustment(
                organisation_id=org_id, employee_id=adj.employee_id, leave_type_id=lt.id,
                year=year, days=-unused, kind=LeaveAdjustmentKind.CARRY_OVER_EXPIRED,
                reason=f"Carried-over days not used by {deadline:%d %b %Y}",
                created_by_label=actor.label))
            total += unused
        if total:
            expired[lt.name] = float(total)
    if expired:
        audit.record(db, actor, action="leave.carry_over_expired", category="leave",
                     summary=f"Expired unused carried-over {year} leave: " + ", ".join(
                         f"{name} {days:g} days" for name, days in expired.items()),
                     details={"year": year, "deadline": deadline.isoformat(),
                              "expired": expired})
    db.commit()
    return {"types": len(types), "expired_days": expired}
