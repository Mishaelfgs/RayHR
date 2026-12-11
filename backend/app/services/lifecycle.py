"""Employee updates, employment history and termination.

Material employment changes are recorded as ``EmployeeEvent`` rows (employment history)
and in the audit trail. Termination is never applied directly: it creates a high-risk
approval, and only an authorised human decision ends employment.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.approvals.service import create_approval, register_decision_handler
from app.automation.catalogue import fmt_date
from app.automation.events import emit
from app.core.errors import BusinessRuleError, ConflictError, NotFoundError, PermissionDeniedError
from app.models import (
    Approval,
    Department,
    EmergencyContact,
    Employee,
    EmployeeEvent,
    Position,
    User,
)
from app.models.enums import (
    ApprovalStatus,
    EmployeeEventType,
    EmploymentStatus,
    RiskLevel,
)
from app.schemas.people import (
    SENSITIVE_FIELDS,
    DepartmentUpdate,
    EmergencyContactIn,
    EmployeeUpdate,
    PositionCreate,
    PositionUpdate,
    TerminationRequest,
)
from app.services import audit
from app.services.audit import Actor
from app.services.people import _ensure_in_org, get_employee

TERMINATION_APPROVAL = "employee_termination"


def record_event(db: Session, actor: Actor, emp: Employee, event_type: EmployeeEventType,
                 summary: str, effective: date, changes: dict | None = None) -> EmployeeEvent:
    ev = EmployeeEvent(organisation_id=emp.organisation_id, employee_id=emp.id,
                       event_type=event_type, effective_date=effective, summary=summary,
                       changes=changes or {}, recorded_by_label=actor.label)
    db.add(ev)
    return ev


def _would_create_cycle(db: Session, org_id: uuid.UUID, emp_id: uuid.UUID,
                        manager_id: uuid.UUID) -> bool:
    seen, current = set(), manager_id
    while current and current not in seen:
        if current == emp_id:
            return True
        seen.add(current)
        current = db.scalar(select(Employee.manager_id).where(
            Employee.id == current, Employee.organisation_id == org_id))
    return False


def _label(db: Session, model: type, obj_id: uuid.UUID | None) -> str | None:
    if obj_id is None:
        return None
    obj = db.get(model, obj_id)
    if obj is None:
        return None
    return getattr(obj, "full_name", None) or getattr(obj, "name", None) or obj.title


def update_employee(db: Session, actor: Actor, permissions: frozenset[str],
                    employee_id: uuid.UUID, data: EmployeeUpdate) -> Employee:
    org_id = actor.organisation_id
    emp = get_employee(db, org_id, employee_id)
    if emp.employment_status == EmploymentStatus.TERMINATED:
        raise BusinessRuleError("Terminated employee records are read-only")
    fields = data.model_fields_set - {"effective_date"}
    if fields & SENSITIVE_FIELDS and "employees.read_sensitive" not in permissions:
        raise PermissionDeniedError("Changing personal data requires employees.read_sensitive")
    _ensure_in_org(db, Department, org_id, data.department_id, "Department")
    _ensure_in_org(db, Position, org_id, data.position_id, "Position")
    _ensure_in_org(db, Employee, org_id, data.manager_id, "Manager")
    if "manager_id" in fields and data.manager_id and _would_create_cycle(
            db, org_id, emp.id, data.manager_id):
        raise BusinessRuleError("This manager would create a reporting loop")
    if "date_of_birth" in fields and data.date_of_birth and data.date_of_birth >= emp.hire_date:
        raise BusinessRuleError("date_of_birth must be before hire_date")

    changes: dict[str, dict[str, Any]] = {}
    for field in sorted(fields):
        new = getattr(data, field)
        if field == "work_email" and new:
            new = new.lower()
        old = getattr(emp, field)
        if old == new:
            continue
        changes[field] = {"from": old, "to": new}
        setattr(emp, field, new)
    if not changes:
        return emp

    effective = data.effective_date or date.today()

    def readable(field: str, value: Any) -> Any:
        model = {"department_id": Department, "position_id": Position,
                 "manager_id": Employee}.get(field)
        return _label(db, model, value) if model else (
            value.value if hasattr(value, "value") else value)

    event_map = {
        "job_title": EmployeeEventType.JOB_CHANGE,
        "department_id": EmployeeEventType.DEPARTMENT_CHANGE,
        "position_id": EmployeeEventType.POSITION_CHANGE,
        "manager_id": EmployeeEventType.MANAGER_CHANGE,
        "employment_status": EmployeeEventType.STATUS_CHANGE,
    }
    for field, ev_type in event_map.items():
        if field in changes:
            before, after = (readable(field, changes[field]["from"]),
                             readable(field, changes[field]["to"]))
            label = field.removesuffix("_id").replace("_", " ")
            record_event(db, actor, emp, ev_type,
                         f"{label.capitalize()}: {before or '—'} → {after or '—'}", effective,
                         {field: {"from": before, "to": after}})

    # Audit: field names always; values only for non-sensitive fields.
    audit_changes = {
        f: ({"from": str(readable(f, c["from"])), "to": str(readable(f, c["to"]))}
            if f not in SENSITIVE_FIELDS else "changed")
        for f, c in changes.items()
    }
    audit.record(db, actor, action="employee.updated", category="people",
                 entity_type="employee", entity_id=emp.id,
                 summary=f"Updated {emp.full_name}: {', '.join(changes)}",
                 details={"changes": audit_changes, "effective_date": effective.isoformat()})
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Another employee already uses this work email") from exc
    db.refresh(emp)
    return emp


def employee_history(db: Session, org_id: uuid.UUID, employee_id: uuid.UUID) -> list:
    get_employee(db, org_id, employee_id)
    return list(db.scalars(
        select(EmployeeEvent).where(EmployeeEvent.employee_id == employee_id,
                                    EmployeeEvent.organisation_id == org_id)
        .order_by(EmployeeEvent.effective_date.desc(), EmployeeEvent.recorded_at.desc())
    ))


def direct_reports(db: Session, org_id: uuid.UUID, employee_id: uuid.UUID) -> list[Employee]:
    return list(db.scalars(
        select(Employee).where(Employee.organisation_id == org_id,
                               Employee.manager_id == employee_id,
                               Employee.employment_status != EmploymentStatus.TERMINATED)
        .order_by(Employee.last_name)
    ).unique())


# --- Termination (approval-gated) -------------------------------------------------------

MAX_NOTICE = timedelta(days=366)


def org_today(db: Session, org_id: uuid.UUID) -> date:
    from app.services.attendance import local_date, org_tz
    return local_date(datetime.now(UTC), org_tz(db, org_id))


def request_termination(db: Session, actor: Actor, employee_id: uuid.UUID,
                        data: TerminationRequest) -> Approval:
    emp = get_employee(db, actor.organisation_id, employee_id)
    if emp.employment_status == EmploymentStatus.TERMINATED:
        raise BusinessRuleError("Employment has already ended")
    if data.termination_date < emp.hire_date:
        raise BusinessRuleError("Termination date cannot be before the hire date")
    if data.termination_date > org_today(db, actor.organisation_id) + MAX_NOTICE:
        raise BusinessRuleError("The last day can be at most a year ahead")
    pending = db.scalar(select(func.count()).select_from(Approval).where(
        Approval.organisation_id == actor.organisation_id,
        Approval.approval_type == TERMINATION_APPROVAL, Approval.subject_id == emp.id,
        Approval.status == ApprovalStatus.PENDING))
    if pending:
        raise ConflictError("A termination request for this employee is already pending")
    approval = create_approval(
        db, actor, approval_type=TERMINATION_APPROVAL,
        title=f"End employment: {emp.full_name} ({emp.employee_number})",
        description=data.reason, risk_level=RiskLevel.HIGH, subject_type="employee",
        subject_id=emp.id,
        payload={"termination_date": data.termination_date.isoformat(), "reason": data.reason},
    )
    record_event(db, actor, emp, EmployeeEventType.TERMINATION_REQUESTED,
                 f"Termination requested, effective {data.termination_date:%d %b %Y}",
                 data.termination_date, {"approval_id": str(approval.id)})
    db.commit()
    db.refresh(approval)
    return approval


@register_decision_handler(TERMINATION_APPROVAL)
def _apply_termination(db: Session, approval: Approval, actor: Actor) -> None:
    """An approved termination ends employment at once if the last day has arrived or
    passed; otherwise it is scheduled and the `terminations` job ends it the night after
    the last day."""
    if approval.status != ApprovalStatus.APPROVED:
        return
    emp = get_employee(db, approval.organisation_id, approval.subject_id)
    if emp.employment_status == EmploymentStatus.TERMINATED:
        raise BusinessRuleError("Employment has already ended")
    end = date.fromisoformat(approval.payload["termination_date"])
    # Leave after the last day is withdrawn now, whether or not the end is scheduled
    # (imported lazily: leave depends on people).
    from app.services.leave import cancel_leave_after
    cancelled = cancel_leave_after(db, actor, emp, end)
    if end <= org_today(db, emp.organisation_id):
        finalise_termination(db, actor, emp, end,
                             f"Employment ended (approved by {actor.label})",
                             leave_cancelled=cancelled)
        return
    emp.termination_date = end
    record_event(db, actor, emp, EmployeeEventType.TERMINATION_SCHEDULED,
                 f"Last day set to {end:%d %b %Y} (approved by {actor.label})", end,
                 {"approval_id": str(approval.id)})
    audit.record(db, actor, action="employee.termination_scheduled", category="people",
                 entity_type="employee", entity_id=emp.id,
                 summary=f"Employment of {emp.full_name} ends after {end:%d %b %Y}",
                 details={"termination_date": end.isoformat(),
                          "leave_requests_cancelled": cancelled})
    emit(db, actor, "employee.leaving", employee=emp,
         extra={"termination.date": fmt_date(end)})


def finalise_termination(db: Session, actor: Actor, emp: Employee, end: date, summary: str,
                         leave_cancelled: int = 0) -> None:
    """End employment: status, history, access and leave. Used on approval and by the
    scheduled job. The caller commits."""
    previous = emp.employment_status.value
    emp.employment_status = EmploymentStatus.TERMINATED
    emp.termination_date = end
    record_event(db, actor, emp, EmployeeEventType.TERMINATED, summary, end,
                 {"employment_status": {"from": previous, "to": "terminated"}})
    # Revoke system access for the leaver's linked account.
    user = db.scalar(select(User).where(User.employee_id == emp.id))
    if user and user.is_active:
        user.is_active = False
        user.token_version += 1
    from app.services.leave import cancel_leave_after
    leave_cancelled += cancel_leave_after(db, actor, emp, end)
    audit.record(db, actor, action="employee.terminated", category="people",
                 entity_type="employee", entity_id=emp.id,
                 summary=f"Employment ended for {emp.full_name}",
                 details={"termination_date": end.isoformat(),
                          "account_deactivated": bool(user),
                          "leave_requests_cancelled": leave_cancelled})
    emit(db, actor, "employee.terminated", employee=emp,
         extra={"termination.date": fmt_date(end)})


def cancel_scheduled_termination(db: Session, actor: Actor, employee_id: uuid.UUID,
                                 reason: str) -> Employee:
    """Withdraw a scheduled last day before it is reached. Leave already withdrawn is not
    restored."""
    emp = get_employee(db, actor.organisation_id, employee_id)
    if emp.employment_status == EmploymentStatus.TERMINATED:
        raise BusinessRuleError("Employment has already ended")
    if not emp.termination_date:
        raise BusinessRuleError("No last day is scheduled for this employee")
    end = emp.termination_date
    emp.termination_date = None
    record_event(db, actor, emp, EmployeeEventType.TERMINATION_CANCELLED,
                 f"Scheduled last day ({end:%d %b %Y}) withdrawn: {reason}",
                 # Dated at the end it cancels, so the history lists it above that end.
                 end, {"termination_date": end.isoformat()})
    audit.record(db, actor, action="employee.termination_cancelled", category="people",
                 entity_type="employee", entity_id=emp.id,
                 summary=f"Withdrew the scheduled end of employment for {emp.full_name} "
                         f"({end:%d %b %Y}): {reason}"[:1000])
    db.commit()
    db.refresh(emp)
    return emp


def due_terminations(db: Session, org_id: uuid.UUID, today: date) -> list[Employee]:
    return list(db.scalars(select(Employee).where(
        Employee.organisation_id == org_id,
        Employee.employment_status != EmploymentStatus.TERMINATED,
        Employee.termination_date.is_not(None), Employee.termination_date < today,
    ).order_by(Employee.termination_date)).unique())


# --- Emergency contacts -----------------------------------------------------------------

def list_contacts(db: Session, org_id: uuid.UUID, employee_id: uuid.UUID) -> list:
    get_employee(db, org_id, employee_id)
    return list(db.scalars(select(EmergencyContact).where(
        EmergencyContact.employee_id == employee_id,
        EmergencyContact.organisation_id == org_id,
    ).order_by(EmergencyContact.is_primary.desc(), EmergencyContact.name)))


def _clear_primary(db: Session, employee_id: uuid.UUID, keep: uuid.UUID | None = None) -> None:
    for c in db.scalars(select(EmergencyContact).where(
            EmergencyContact.employee_id == employee_id, EmergencyContact.is_primary)):
        if c.id != keep:
            c.is_primary = False


def add_contact(db: Session, actor: Actor, employee_id: uuid.UUID,
                data: EmergencyContactIn) -> EmergencyContact:
    emp = get_employee(db, actor.organisation_id, employee_id)
    if data.is_primary:
        _clear_primary(db, emp.id)
    c = EmergencyContact(organisation_id=actor.organisation_id, employee_id=emp.id,
                         **data.model_dump())
    db.add(c)
    db.flush()
    audit.record(db, actor, action="employee.emergency_contact_added", category="people",
                 entity_type="employee", entity_id=emp.id,
                 summary=f"Added an emergency contact for {emp.full_name}")
    db.commit()
    return c


def update_contact(db: Session, actor: Actor, employee_id: uuid.UUID, contact_id: uuid.UUID,
                   data: EmergencyContactIn) -> EmergencyContact:
    emp = get_employee(db, actor.organisation_id, employee_id)
    c = db.scalar(select(EmergencyContact).where(EmergencyContact.id == contact_id,
                                                 EmergencyContact.employee_id == emp.id))
    if not c:
        raise NotFoundError("Emergency contact not found")
    if data.is_primary:
        _clear_primary(db, emp.id, keep=c.id)
    for k, v in data.model_dump().items():
        setattr(c, k, v)
    audit.record(db, actor, action="employee.emergency_contact_updated", category="people",
                 entity_type="employee", entity_id=emp.id,
                 summary=f"Updated an emergency contact for {emp.full_name}")
    db.commit()
    return c


def delete_contact(db: Session, actor: Actor, employee_id: uuid.UUID,
                   contact_id: uuid.UUID) -> None:
    emp = get_employee(db, actor.organisation_id, employee_id)
    c = db.scalar(select(EmergencyContact).where(EmergencyContact.id == contact_id,
                                                 EmergencyContact.employee_id == emp.id))
    if not c:
        raise NotFoundError("Emergency contact not found")
    db.delete(c)
    audit.record(db, actor, action="employee.emergency_contact_removed", category="people",
                 entity_type="employee", entity_id=emp.id,
                 summary=f"Removed an emergency contact for {emp.full_name}")
    db.commit()


# --- Departments & positions ------------------------------------------------------------

def update_department(db: Session, actor: Actor, department_id: uuid.UUID,
                      data: DepartmentUpdate) -> Department:
    org_id = actor.organisation_id
    dept = db.scalar(select(Department).where(Department.id == department_id,
                                              Department.organisation_id == org_id))
    if not dept:
        raise NotFoundError("Department not found")
    fields = data.model_fields_set
    if "parent_id" in fields and data.parent_id:
        _ensure_in_org(db, Department, org_id, data.parent_id, "Parent department")
        seen, cur = set(), data.parent_id
        while cur and cur not in seen:
            if cur == dept.id:
                raise BusinessRuleError("A department cannot sit under itself")
            seen.add(cur)
            cur = db.scalar(select(Department.parent_id).where(Department.id == cur))
    if "head_employee_id" in fields:
        _ensure_in_org(db, Employee, org_id, data.head_employee_id, "Department head")
    if "name" in fields and data.name is None:
        raise BusinessRuleError("name cannot be cleared")
    changed = []
    for f in fields:
        if getattr(dept, f) != getattr(data, f):
            setattr(dept, f, getattr(data, f))
            changed.append(f)
    if changed:
        audit.record(db, actor, action="department.updated", category="people",
                     entity_type="department", entity_id=dept.id,
                     summary=f"Updated department {dept.name}: {', '.join(sorted(changed))}")
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise ConflictError("A department with this name already exists") from exc
    return dept


def list_positions(db: Session, org_id: uuid.UUID) -> list[tuple[Position, int]]:
    filled = (
        select(Employee.position_id, func.count().label("n"))
        .where(Employee.organisation_id == org_id,
               Employee.employment_status != EmploymentStatus.TERMINATED)
        .group_by(Employee.position_id).subquery()
    )
    rows = db.execute(
        select(Position, func.coalesce(filled.c.n, 0))
        .outerjoin(filled, filled.c.position_id == Position.id)
        .where(Position.organisation_id == org_id)
        .order_by(Position.code)
    ).unique()
    return [(p, n) for p, n in rows]


def create_position(db: Session, actor: Actor, data: PositionCreate) -> Position:
    _ensure_in_org(db, Department, actor.organisation_id, data.department_id, "Department")
    pos = Position(organisation_id=actor.organisation_id, **data.model_dump())
    db.add(pos)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("A position with this code already exists") from exc
    audit.record(db, actor, action="position.created", category="people",
                 entity_type="position", entity_id=pos.id,
                 summary=f"Created position {pos.title} ({pos.code}), headcount "
                         f"{pos.budgeted_headcount}")
    db.commit()
    db.refresh(pos)
    return pos


def update_position(db: Session, actor: Actor, position_id: uuid.UUID,
                    data: PositionUpdate) -> Position:
    pos = db.scalar(select(Position).where(Position.id == position_id,
                                           Position.organisation_id == actor.organisation_id))
    if not pos:
        raise NotFoundError("Position not found")
    fields = data.model_fields_set
    if "department_id" in fields:
        _ensure_in_org(db, Department, actor.organisation_id, data.department_id, "Department")
    for required in ("title", "budgeted_headcount", "is_active"):
        if required in fields and getattr(data, required) is None:
            raise BusinessRuleError(f"{required} cannot be cleared")
    changes = {}
    for f in fields:
        if getattr(pos, f) != getattr(data, f):
            changes[f] = {"from": str(getattr(pos, f)), "to": str(getattr(data, f))}
            setattr(pos, f, getattr(data, f))
    if changes:
        audit.record(db, actor, action="position.updated", category="people",
                     entity_type="position", entity_id=pos.id,
                     summary=f"Updated position {pos.title} ({pos.code})",
                     details={"changes": changes})
        db.commit()
        db.refresh(pos)
    return pos
