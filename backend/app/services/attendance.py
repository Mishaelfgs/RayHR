"""Attendance: clocking in and out, time records, corrections and absence reporting.

Rules (all deterministic):
  * Worked time = (clock_out - clock_in) - break minutes. A record's ``work_date`` is the
    local date of its clock-in in the organisation's timezone.
  * One open record per person. A shift longer than ``MAX_SHIFT_HOURS`` can't be closed
    by clocking out: it has to be fixed through a correction, which a person approves.
  * Records never overlap.
  * Employees change past records only through correction requests, decided by their
    line manager (or HR) in the Approval Centre. HR can enter or edit records directly
    with a reason; every change is audited with the before and after times.
  * Absence = a working day (weekday, not a public holiday) on or after the tracking
    start date, while employed, with no time recorded and no approved leave.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.approvals.service import cancel_approval, create_approval, register_decision_handler
from app.core.errors import BusinessRuleError, ConflictError, NotFoundError, PermissionDeniedError
from app.models import (
    Approval,
    AttendanceCorrection,
    AttendanceRecord,
    Employee,
    LeaveRequest,
    LeaveType,
    Organisation,
    PublicHoliday,
    User,
)
from app.models.enums import (
    ActorType,
    ApprovalStatus,
    AttendanceSource,
    CorrectionStatus,
    EmploymentStatus,
    LeaveRequestStatus,
    RiskLevel,
)
from app.schemas.attendance import (
    AbsenceReport,
    AbsenceRow,
    AttendanceSettings,
    ClockIn,
    ClockOut,
    CorrectionCreate,
    ManualRecord,
    RecordRead,
    RecordUpdate,
    Timesheet,
    TimesheetDay,
)
from app.schemas.people import EmployeeRef
from app.services import audit
from app.services.audit import Actor

CORRECTION_APPROVAL = "attendance_correction"
MAX_SHIFT_HOURS = 16
CORRECTION_WINDOW_DAYS = 60
MAX_RANGE_DAYS = 62
READ_ALL = "attendance.read_all"
MANAGE = "attendance.manage"
CLOCKABLE = (EmploymentStatus.ACTIVE, EmploymentStatus.ONBOARDING, EmploymentStatus.ON_LEAVE)


def _now() -> datetime:
    return datetime.now(UTC)


def org_tz(db: Session, org_id: uuid.UUID) -> ZoneInfo:
    name = db.scalar(select(Organisation.timezone).where(Organisation.id == org_id)) or "UTC"
    try:
        return ZoneInfo(name)
    except Exception:  # an unknown zone name must not break attendance
        return ZoneInfo("UTC")


def local_date(moment: datetime, tz: ZoneInfo) -> date:
    return moment.astimezone(tz).date()


def _fmt(moment: datetime, tz: ZoneInfo) -> str:
    return moment.astimezone(tz).strftime("%d %b %H:%M")


def my_employee(db: Session, actor: Actor) -> Employee | None:
    if actor.type != ActorType.USER or actor.id is None:
        return None
    emp_id = db.scalar(select(User.employee_id).where(User.id == actor.id))
    return db.get(Employee, emp_id) if emp_id else None


def _require_person(actor: Actor, what: str) -> None:
    if actor.type != ActorType.USER:
        raise PermissionDeniedError(f"{what} needs a person; automated actors cannot do it")


# --- Scope -------------------------------------------------------------------------------

def _scope(db: Session, actor: Actor, permissions: frozenset[str], column):
    """None = everyone; otherwise yourself and your direct reports."""
    if READ_ALL in permissions:
        return None
    me = my_employee(db, actor)
    if me is None:
        return column.is_(None)
    reports = select(Employee.id).where(Employee.manager_id == me.id)
    return or_(column == me.id, column.in_(reports))


def _visible_employee(db: Session, actor: Actor, permissions: frozenset[str],
                      employee_id: uuid.UUID) -> Employee:
    emp = db.scalar(select(Employee).where(Employee.id == employee_id,
                                           Employee.organisation_id == actor.organisation_id))
    if emp and READ_ALL not in permissions:
        me = my_employee(db, actor)
        if me is None or (emp.id != me.id and emp.manager_id != me.id):
            emp = None
    if not emp:
        raise NotFoundError("Employee not found")
    return emp


# --- Shared checks -----------------------------------------------------------------------

def _overlaps(db: Session, employee_id: uuid.UUID, start: datetime, end: datetime | None,
              exclude: uuid.UUID | None = None) -> AttendanceRecord | None:
    far_future = datetime(9999, 1, 1, tzinfo=UTC)
    stmt = select(AttendanceRecord).where(
        AttendanceRecord.employee_id == employee_id,
        AttendanceRecord.clock_in < (end or far_future),
        func.coalesce(AttendanceRecord.clock_out, far_future) > start)
    if exclude:
        stmt = stmt.where(AttendanceRecord.id != exclude)
    return db.scalar(stmt.limit(1))


def _check_times(db: Session, employee: Employee, clock_in: datetime, clock_out: datetime,
                 exclude: uuid.UUID | None, tz: ZoneInfo) -> None:
    if clock_out > _now() + timedelta(minutes=1):
        raise BusinessRuleError("Times can't be in the future")
    if clock_out - clock_in > timedelta(hours=MAX_SHIFT_HOURS):
        raise BusinessRuleError(f"A single record can't be longer than {MAX_SHIFT_HOURS} hours")
    if local_date(clock_in, tz) < employee.hire_date:
        raise BusinessRuleError("That's before the employee's start date")
    clash = _overlaps(db, employee.id, clock_in, clock_out, exclude)
    if clash:
        end = _fmt(clash.clock_out, tz) if clash.clock_out else "now (still clocked in)"
        raise ConflictError(f"Overlaps another record ({_fmt(clash.clock_in, tz)} – {end})")


def _snapshot(rec: AttendanceRecord) -> dict:
    return {"clock_in": rec.clock_in.isoformat(),
            "clock_out": rec.clock_out.isoformat() if rec.clock_out else None,
            "break_minutes": rec.break_minutes, "source": rec.source.value}


# --- Clocking ----------------------------------------------------------------------------

def _clocking_employee(db: Session, actor: Actor) -> Employee:
    _require_person(actor, "Clocking in or out")
    emp = my_employee(db, actor)
    if emp is None:
        raise BusinessRuleError("Your account isn't linked to an employee record")
    if emp.employment_status not in CLOCKABLE:
        raise BusinessRuleError("Your employment status doesn't allow clocking in")
    db.execute(select(Employee.id).where(Employee.id == emp.id).with_for_update())
    return emp


def open_record(db: Session, employee_id: uuid.UUID) -> AttendanceRecord | None:
    return db.scalar(select(AttendanceRecord).where(AttendanceRecord.employee_id == employee_id,
                                                    AttendanceRecord.clock_out.is_(None)))


def clock_in(db: Session, actor: Actor, data: ClockIn) -> AttendanceRecord:
    emp = _clocking_employee(db, actor)
    tz = org_tz(db, actor.organisation_id)
    current = open_record(db, emp.id)
    if current:
        raise ConflictError(f"You're already clocked in since {_fmt(current.clock_in, tz)}")
    now = _now()
    if local_date(now, tz) < emp.hire_date:
        raise BusinessRuleError("You can clock in from your start date")
    last = db.scalar(select(func.max(AttendanceRecord.clock_out))
                     .where(AttendanceRecord.employee_id == emp.id))
    if last and last > now:
        raise ConflictError("A recorded shift ends later than now; ask HR to check your records")
    rec = AttendanceRecord(organisation_id=actor.organisation_id, employee_id=emp.id,
                           work_date=local_date(now, tz), clock_in=now,
                           note=(data.note or "").strip() or None, created_by_user_id=actor.id)
    db.add(rec)
    audit.record(db, actor, action="attendance.clock_in", category="attendance",
                 summary=f"{emp.full_name} clocked in", entity_type="attendance_record",
                 entity_id=rec.id)
    db.commit()
    db.refresh(rec)
    return rec


def clock_out(db: Session, actor: Actor, data: ClockOut) -> AttendanceRecord:
    emp = _clocking_employee(db, actor)
    tz = org_tz(db, actor.organisation_id)
    rec = open_record(db, emp.id)
    if not rec:
        raise BusinessRuleError("You aren't clocked in")
    now = _now()
    if now - rec.clock_in > timedelta(hours=MAX_SHIFT_HOURS):
        raise BusinessRuleError(
            f"You've been clocked in since {_fmt(rec.clock_in, tz)}, longer than "
            f"{MAX_SHIFT_HOURS} hours. Request a correction with your actual finish time.")
    if (now - rec.clock_in).total_seconds() / 60 <= data.break_minutes and data.break_minutes:
        raise BusinessRuleError("The break is longer than the time worked")
    rec.clock_out = now
    rec.break_minutes = data.break_minutes
    if data.note and data.note.strip():
        rec.note = "\n".join(filter(None, [rec.note, data.note.strip()]))
    audit.record(db, actor, action="attendance.clock_out", category="attendance",
                 summary=f"{emp.full_name} clocked out ({rec.worked_minutes} min)",
                 entity_type="attendance_record", entity_id=rec.id)
    db.commit()
    db.refresh(rec)
    return rec


def my_status(db: Session, actor: Actor) -> dict:
    tz = org_tz(db, actor.organisation_id)
    today = local_date(_now(), tz)
    emp = my_employee(db, actor)
    out = {"linked": emp is not None, "timezone": str(tz), "today": today, "open_record": None,
           "today_minutes": 0, "week_minutes": 0, "max_shift_hours": MAX_SHIFT_HOURS}
    if emp is None:
        return out
    monday = today - timedelta(days=today.weekday())
    recs = list(db.scalars(select(AttendanceRecord).where(
        AttendanceRecord.employee_id == emp.id, AttendanceRecord.work_date >= monday)))
    out["open_record"] = open_record(db, emp.id)
    out["today_minutes"] = sum(r.worked_minutes or 0 for r in recs if r.work_date == today)
    out["week_minutes"] = sum(r.worked_minutes or 0 for r in recs)
    return out


# --- Records -----------------------------------------------------------------------------

def _range(start: date | None, end: date | None, today: date) -> tuple[date, date]:
    end = end or today
    start = start or end - timedelta(days=13)
    if start > end:
        raise BusinessRuleError("The start date is after the end date")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise BusinessRuleError(f"Choose a range of at most {MAX_RANGE_DAYS} days")
    return start, end


def list_records(db: Session, actor: Actor, permissions: frozenset[str], *, scope: str,
                 employee_id: uuid.UUID | None, start: date | None, end: date | None,
                 open_only: bool = False) -> list:
    tz = org_tz(db, actor.organisation_id)
    start, end = _range(start, end, local_date(_now(), tz))
    stmt = (select(AttendanceRecord).join(Employee, AttendanceRecord.employee_id == Employee.id)
            .where(AttendanceRecord.organisation_id == actor.organisation_id,
                   AttendanceRecord.work_date.between(start, end)))
    me = my_employee(db, actor)
    if scope == "mine":
        stmt = stmt.where(AttendanceRecord.employee_id == (me.id if me else None))
    else:
        cond = _scope(db, actor, permissions, AttendanceRecord.employee_id)
        if scope == "all" and cond is not None:
            raise PermissionDeniedError("Only HR can see everyone's attendance")
        if cond is not None:
            stmt = stmt.where(cond, AttendanceRecord.employee_id != (me.id if me else None))
    if employee_id:
        stmt = stmt.where(AttendanceRecord.employee_id == employee_id)
    if open_only:
        stmt = stmt.where(AttendanceRecord.clock_out.is_(None))
    return list(db.scalars(stmt.order_by(AttendanceRecord.work_date.desc(), Employee.last_name,
                                         AttendanceRecord.clock_in.desc()).limit(1000)))


def _get_record(db: Session, actor: Actor, record_id: uuid.UUID, *,
                lock: bool = False) -> AttendanceRecord:
    stmt = select(AttendanceRecord).where(AttendanceRecord.id == record_id,
                                          AttendanceRecord.organisation_id == actor.organisation_id)
    if lock:
        stmt = stmt.with_for_update(of=AttendanceRecord)
    rec = db.scalar(stmt)
    if not rec:
        raise NotFoundError("Record not found")
    return rec


def add_manual(db: Session, actor: Actor, data: ManualRecord) -> AttendanceRecord:
    _require_person(actor, "Entering time records")
    emp = db.scalar(select(Employee).where(Employee.id == data.employee_id,
                                           Employee.organisation_id == actor.organisation_id)
                    .with_for_update(of=Employee))
    if not emp:
        raise NotFoundError("Employee not found")
    tz = org_tz(db, actor.organisation_id)
    _check_times(db, emp, data.clock_in, data.clock_out, None, tz)
    rec = AttendanceRecord(organisation_id=actor.organisation_id, employee_id=emp.id,
                           work_date=local_date(data.clock_in, tz), clock_in=data.clock_in,
                           clock_out=data.clock_out, break_minutes=data.break_minutes,
                           source=AttendanceSource.MANUAL, note=data.reason.strip(),
                           created_by_user_id=actor.id)
    db.add(rec)
    db.flush()
    audit.record(db, actor, action="attendance.record_added", category="attendance",
                 summary=f"Added a time record for {emp.full_name} on {rec.work_date:%d %b %Y}",
                 entity_type="attendance_record", entity_id=rec.id,
                 details={"after": _snapshot(rec), "reason": data.reason.strip()})
    db.commit()
    db.refresh(rec)
    return rec


def update_record(db: Session, actor: Actor, record_id: uuid.UUID,
                  data: RecordUpdate) -> AttendanceRecord:
    _require_person(actor, "Editing time records")
    rec = _get_record(db, actor, record_id, lock=True)
    tz = org_tz(db, actor.organisation_id)
    _check_times(db, rec.employee, data.clock_in, data.clock_out, rec.id, tz)
    before = _snapshot(rec)
    rec.clock_in, rec.clock_out = data.clock_in, data.clock_out
    rec.break_minutes = data.break_minutes
    rec.work_date = local_date(data.clock_in, tz)
    rec.source = AttendanceSource.MANUAL
    rec.note = "\n".join(filter(None, [rec.note, f"Edited by HR: {data.reason.strip()}"]))
    audit.record(db, actor, action="attendance.record_edited", category="attendance",
                 summary=f"Edited a time record for {rec.employee.full_name} on "
                         f"{rec.work_date:%d %b %Y}",
                 entity_type="attendance_record", entity_id=rec.id,
                 details={"before": before, "after": _snapshot(rec),
                          "reason": data.reason.strip()})
    db.commit()
    db.refresh(rec)
    return rec


def delete_record(db: Session, actor: Actor, record_id: uuid.UUID, reason: str) -> None:
    _require_person(actor, "Deleting time records")
    rec = _get_record(db, actor, record_id, lock=True)
    pending = db.scalar(select(AttendanceCorrection.id).where(
        AttendanceCorrection.record_id == rec.id,
        AttendanceCorrection.status == CorrectionStatus.PENDING))
    if pending:
        raise ConflictError("A correction for this record is waiting for a decision")
    audit.record(db, actor, action="attendance.record_deleted", category="attendance",
                 summary=f"Deleted a time record for {rec.employee.full_name} on "
                         f"{rec.work_date:%d %b %Y}",
                 entity_type="attendance_record", entity_id=rec.id,
                 details={"before": _snapshot(rec), "reason": reason.strip()})
    db.delete(rec)
    db.commit()


# --- Corrections -------------------------------------------------------------------------

def _approver_user(db: Session, emp: Employee) -> User | None:
    if not emp.manager_id:
        return None
    return db.scalar(select(User).where(User.employee_id == emp.manager_id, User.is_active))


def request_correction(db: Session, actor: Actor, data: CorrectionCreate) -> AttendanceCorrection:
    _require_person(actor, "Requesting a correction")
    emp = my_employee(db, actor)
    if emp is None:
        raise BusinessRuleError("Your account isn't linked to an employee record")
    db.execute(select(Employee.id).where(Employee.id == emp.id).with_for_update())
    tz = org_tz(db, actor.organisation_id)
    rec = None
    if data.record_id:
        rec = db.scalar(select(AttendanceRecord).where(AttendanceRecord.id == data.record_id,
                                                       AttendanceRecord.employee_id == emp.id))
        if not rec:
            raise NotFoundError("Record not found")
        if db.scalar(select(AttendanceCorrection.id).where(
                AttendanceCorrection.record_id == rec.id,
                AttendanceCorrection.status == CorrectionStatus.PENDING)):
            raise ConflictError("A correction for this record is already waiting for a decision")
    today = local_date(_now(), tz)
    if local_date(data.clock_in, tz) < today - timedelta(days=CORRECTION_WINDOW_DAYS):
        raise BusinessRuleError(
            f"Corrections can go back {CORRECTION_WINDOW_DAYS} days; ask HR for older changes")
    _check_times(db, emp, data.clock_in, data.clock_out, rec.id if rec else None, tz)
    corr = AttendanceCorrection(
        organisation_id=actor.organisation_id, employee_id=emp.id,
        record_id=rec.id if rec else None, work_date=local_date(data.clock_in, tz),
        clock_in=data.clock_in, clock_out=data.clock_out, break_minutes=data.break_minutes,
        reason=data.reason.strip(), requested_by_user_id=actor.id,
        record_label=(f"{_fmt(rec.clock_in, tz)} – "
                      f"{_fmt(rec.clock_out, tz) if rec.clock_out else 'open'}") if rec else None)
    db.add(corr)
    db.flush()
    approver = _approver_user(db, emp)
    if approver and approver.id == actor.id:
        approver = None
    what = "Fix" if rec else "Add"
    approval = create_approval(
        db, actor, approval_type=CORRECTION_APPROVAL,
        title=f"{what} time record: {emp.full_name}, {_fmt(data.clock_in, tz)} – "
              f"{data.clock_out.astimezone(tz):%H:%M}",
        description=data.reason.strip(), risk_level=RiskLevel.LOW,
        subject_type="attendance_correction", subject_id=corr.id,
        assignee_user_id=approver.id if approver else None,
        required_permission="approvals.decide" if approver else MANAGE,
        payload={"employee_id": str(emp.id), "record_id": str(rec.id) if rec else None})
    corr.approval_id = approval.id
    audit.record(db, actor, action="attendance.correction_requested", category="attendance",
                 summary=f"{emp.full_name} asked to {what.lower()} a time record on "
                         f"{corr.work_date:%d %b %Y}",
                 entity_type="attendance_correction", entity_id=corr.id)
    db.commit()
    db.refresh(corr)
    return corr


@register_decision_handler(CORRECTION_APPROVAL)
def _apply_correction(db: Session, approval: Approval, actor: Actor) -> None:
    corr = db.scalar(select(AttendanceCorrection).where(
        AttendanceCorrection.id == approval.subject_id).with_for_update(of=AttendanceCorrection))
    if not corr or corr.status != CorrectionStatus.PENDING:
        raise BusinessRuleError("This correction is no longer pending")
    corr.decision_note = approval.decision_note
    if approval.status != ApprovalStatus.APPROVED:
        corr.status = CorrectionStatus.REJECTED
        return
    tz = org_tz(db, corr.organisation_id)
    rec = db.get(AttendanceRecord, corr.record_id) if corr.record_id else None
    if corr.record_id and rec is None:
        raise BusinessRuleError("The record has been deleted since this was requested")
    clash = _overlaps(db, corr.employee_id, corr.clock_in, corr.clock_out,
                      rec.id if rec else None)
    if clash:
        raise ConflictError("The corrected times now overlap another record")
    if rec:
        corr.previous = _snapshot(rec)
    else:
        rec = AttendanceRecord(organisation_id=corr.organisation_id, employee_id=corr.employee_id,
                               created_by_user_id=corr.requested_by_user_id)
        db.add(rec)
    rec.clock_in, rec.clock_out = corr.clock_in, corr.clock_out
    rec.break_minutes = corr.break_minutes
    rec.work_date = local_date(corr.clock_in, tz)
    rec.source = AttendanceSource.CORRECTION
    rec.note = "\n".join(filter(None, [rec.note, f"Corrected: {corr.reason}"]))
    db.flush()
    corr.record_id = rec.id
    corr.status = CorrectionStatus.APPROVED


def correction_extras(corr: AttendanceCorrection, actor: Actor) -> dict:
    return {"can_cancel": corr.status == CorrectionStatus.PENDING
            and corr.requested_by_user_id == actor.id}


def list_corrections(db: Session, actor: Actor, permissions: frozenset[str], *, scope: str,
                     status: CorrectionStatus | None) -> list:
    stmt = select(AttendanceCorrection).where(
        AttendanceCorrection.organisation_id == actor.organisation_id)
    me = my_employee(db, actor)
    if scope == "mine":
        stmt = stmt.where(AttendanceCorrection.employee_id == (me.id if me else None))
    else:
        cond = _scope(db, actor, permissions, AttendanceCorrection.employee_id)
        if cond is not None:
            stmt = stmt.where(cond)
    if status:
        stmt = stmt.where(AttendanceCorrection.status == status)
    return list(db.scalars(stmt.order_by(AttendanceCorrection.created_at.desc()).limit(200)))


def cancel_correction(db: Session, actor: Actor, correction_id: uuid.UUID) -> AttendanceCorrection:
    corr = db.scalar(select(AttendanceCorrection).where(
        AttendanceCorrection.id == correction_id,
        AttendanceCorrection.organisation_id == actor.organisation_id)
        .with_for_update(of=AttendanceCorrection))
    if not corr or corr.requested_by_user_id != actor.id:
        raise NotFoundError("Correction not found")
    if corr.status != CorrectionStatus.PENDING:
        raise BusinessRuleError("Only a pending correction can be cancelled")
    corr.status = CorrectionStatus.CANCELLED
    approval = db.get(Approval, corr.approval_id) if corr.approval_id else None
    if approval:
        cancel_approval(db, actor, approval, "Withdrawn by the requester")
    audit.record(db, actor, action="attendance.correction_cancelled", category="attendance",
                 summary="Withdrew a time correction request",
                 entity_type="attendance_correction", entity_id=corr.id)
    db.commit()
    db.refresh(corr)
    return corr


# --- Timesheets and absence --------------------------------------------------------------

def get_settings(db: Session, org_id: uuid.UUID) -> AttendanceSettings:
    org = db.get(Organisation, org_id)
    raw = (org.settings or {}).get("attendance", {}) if org else {}
    return AttendanceSettings.model_validate(raw)


def update_settings(db: Session, actor: Actor, data: AttendanceSettings) -> AttendanceSettings:
    _require_person(actor, "Changing attendance settings")
    org = db.scalar(select(Organisation).where(Organisation.id == actor.organisation_id)
                    .with_for_update())
    before = (org.settings or {}).get("attendance", {})
    org.settings = {**(org.settings or {}), "attendance": data.model_dump(mode="json")}
    audit.record(db, actor, action="attendance.settings_changed", category="attendance",
                 summary="Changed attendance tracking settings", entity_type="organisation",
                 entity_id=org.id, details={"before": before,
                                            "after": data.model_dump(mode="json")})
    db.commit()
    return data


def _calendar(db: Session, org_id: uuid.UUID, start: date, end: date,
              employee_ids: list[uuid.UUID]):
    holidays = {h.holiday_date: h.name for h in db.scalars(select(PublicHoliday).where(
        PublicHoliday.organisation_id == org_id, PublicHoliday.holiday_date.between(start, end)))}
    leave: dict[tuple[uuid.UUID, date], str] = {}
    rows = db.execute(select(LeaveRequest, LeaveType.name).join(LeaveType).where(
        LeaveRequest.employee_id.in_(employee_ids),
        LeaveRequest.status == LeaveRequestStatus.APPROVED,
        LeaveRequest.start_date <= end, LeaveRequest.end_date >= start)).all()
    for req, name in rows:
        d = max(req.start_date, start)
        while d <= min(req.end_date, end):
            leave[(req.employee_id, d)] = name + (" (half day)" if req.half_day else "")
            d += timedelta(days=1)
    return holidays, leave


def _employed_on(emp: Employee, d: date) -> bool:
    return d >= emp.hire_date and (emp.termination_date is None or d <= emp.termination_date)


def timesheet(db: Session, actor: Actor, permissions: frozenset[str], employee_id: uuid.UUID,
              start: date | None, end: date | None) -> Timesheet:
    emp = _visible_employee(db, actor, permissions, employee_id)
    tz = org_tz(db, actor.organisation_id)
    today = local_date(_now(), tz)
    start, end = _range(start, end, today)
    tracking_from = get_settings(db, actor.organisation_id).tracking_from
    records = list(db.scalars(select(AttendanceRecord).where(
        AttendanceRecord.employee_id == emp.id, AttendanceRecord.work_date.between(start, end))
        .order_by(AttendanceRecord.clock_in)))
    holidays, leave = _calendar(db, actor.organisation_id, start, end, [emp.id])
    days, total, worked, absent = [], 0, 0, 0
    d = end
    while d >= start:
        recs = [r for r in records if r.work_date == d]
        minutes = sum(r.worked_minutes or 0 for r in recs)
        lv, hol = leave.get((emp.id, d)), holidays.get(d)
        if recs:
            kind = "worked"
        elif d > today:
            kind = "future"
        elif not _employed_on(emp, d):
            kind = "not_employed"
        elif lv:
            kind = "leave"
        elif hol:
            kind = "holiday"
        elif d.weekday() >= 5:
            kind = "weekend"
        elif tracking_from is None or d < tracking_from or d == today:
            kind = "not_tracked"
        else:
            kind = "absent"
        total += minutes
        worked += kind == "worked"
        absent += kind == "absent"
        days.append(TimesheetDay(date=d, kind=kind, minutes=minutes,
                                 records=[RecordRead.model_validate(r) for r in recs],
                                 leave=lv, holiday=hol))
        d -= timedelta(days=1)
    return Timesheet(employee=EmployeeRef.model_validate(emp), start=start, end=end, days=days,
                     total_minutes=total, days_worked=worked, days_absent=absent)


REPORTED_STATUSES = (EmploymentStatus.ACTIVE, EmploymentStatus.ONBOARDING)


def absence_report(db: Session, actor: Actor, permissions: frozenset[str], *,
                   start: date | None, end: date | None) -> AbsenceReport:
    """Working days with no time recorded and no approved leave. Today is excluded because
    the day isn't over. Only people currently expected to clock in are checked: active and
    onboarding staff. Anyone HR has marked as on leave, suspended or terminated is left out."""
    tz = org_tz(db, actor.organisation_id)
    today = local_date(_now(), tz)
    yesterday = today - timedelta(days=1)
    start, end = _range(start, min(end or yesterday, yesterday), yesterday)
    tracking_from = get_settings(db, actor.organisation_id).tracking_from
    stmt = select(Employee).where(Employee.organisation_id == actor.organisation_id,
                                  Employee.employment_status.in_(REPORTED_STATUSES))
    cond = _scope(db, actor, permissions, Employee.id)
    me = my_employee(db, actor)
    if cond is not None:
        # Line managers: their direct reports only.
        stmt = stmt.where(Employee.manager_id == (me.id if me else None))
    emps = list(db.scalars(stmt.order_by(Employee.last_name, Employee.first_name)))
    report = AbsenceReport(start=start, end=end, tracking_from=tracking_from, rows=[],
                           employees_checked=len(emps))
    if tracking_from is None or not emps:
        return report
    first = max(start, tracking_from)
    if first > end:
        return report
    holidays, leave = _calendar(db, actor.organisation_id, first, end, [e.id for e in emps])
    worked = set(db.execute(select(AttendanceRecord.employee_id, AttendanceRecord.work_date)
                            .where(AttendanceRecord.employee_id.in_([e.id for e in emps]),
                                   AttendanceRecord.work_date.between(first, end))).all())
    d = end
    while d >= first:
        if d.weekday() < 5 and d not in holidays:
            for e in emps:
                if (_employed_on(e, d) and (e.id, d) not in worked and (e.id, d) not in leave):
                    report.rows.append(AbsenceRow(employee=EmployeeRef.model_validate(e), date=d))
        d -= timedelta(days=1)
    return report

