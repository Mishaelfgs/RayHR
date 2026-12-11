"""Employee and department business services (deterministic, permission-agnostic).

Callers (API routes, workflows, agent tools) are responsible for authorising the actor;
these functions enforce business rules and write audit events. Tenant scoping is applied
explicitly here *and* enforced by Postgres RLS.
"""

import uuid
from typing import Literal

from sqlalchemy import Select, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.automation.events import emit
from app.core.errors import BusinessRuleError, ConflictError, NotFoundError
from app.models import Department, Employee, EmployeeEvent, Position
from app.models.enums import EmployeeEventType, EmploymentStatus
from app.schemas.people import DepartmentCreate, EmployeeCreate
from app.services import audit
from app.services.audit import Actor

SortField = Literal["last_name", "hire_date", "employee_number", "job_title", "created_at"]


def _employee_query(org_id: uuid.UUID) -> Select:
    return select(Employee).where(Employee.organisation_id == org_id)


def like_escape(term: str) -> str:
    """Escapes LIKE wildcards so user input is matched literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_employees(
    db: Session, org_id: uuid.UUID, *, q: str | None = None,
    department_id: uuid.UUID | None = None, status: EmploymentStatus | None = None,
    sort: SortField = "last_name", direction: Literal["asc", "desc"] = "asc",
    page: int = 1, page_size: int = 25,
) -> tuple[list[Employee], int]:
    stmt = _employee_query(org_id)
    # Every word must match some field, so "Elena Okafor" or "okafor engineer" both work.
    for term in (q or "").lower().split()[:6]:
        like = f"%{like_escape(term)}%"
        stmt = stmt.where(or_(*(func.lower(col).like(like, escape="\\") for col in (
            Employee.first_name, Employee.last_name, Employee.preferred_name,
            Employee.work_email, Employee.employee_number, Employee.job_title))))
    if department_id:
        stmt = stmt.where(Employee.department_id == department_id)
    if status:
        stmt = stmt.where(Employee.employment_status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    col = getattr(Employee, sort)
    order = col.desc() if direction == "desc" else col.asc()
    stmt = stmt.order_by(order, Employee.id).offset((page - 1) * page_size).limit(page_size)
    return list(db.scalars(stmt).unique()), total


def get_employee(db: Session, org_id: uuid.UUID, employee_id: uuid.UUID) -> Employee:
    emp = db.scalar(_employee_query(org_id).where(Employee.id == employee_id))
    if not emp:
        raise NotFoundError("Employee not found")
    return emp


def _ensure_in_org(db: Session, model: type, org_id: uuid.UUID, obj_id: uuid.UUID | None,
                   label: str) -> None:
    if obj_id is None:
        return
    exists = db.scalar(select(model.id).where(model.id == obj_id,
                                              model.organisation_id == org_id))
    if not exists:
        raise BusinessRuleError(f"{label} does not exist in this organisation")


def create_employee(db: Session, actor: Actor, data: EmployeeCreate, *,
                    commit: bool = True) -> Employee:
    """Creates the record, its "hired" history event and an audit entry. With
    ``commit=False`` the caller finishes the transaction (used by recruitment hires)."""
    org_id = actor.organisation_id
    _ensure_in_org(db, Department, org_id, data.department_id, "Department")
    _ensure_in_org(db, Position, org_id, data.position_id, "Position")
    _ensure_in_org(db, Employee, org_id, data.manager_id, "Manager")
    emp = Employee(organisation_id=org_id, **data.model_dump())
    emp.work_email = emp.work_email.lower()
    db.add(emp)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("An employee with this number or work email already exists") from exc
    db.add(EmployeeEvent(organisation_id=org_id, employee_id=emp.id,
                         event_type=EmployeeEventType.HIRED, effective_date=emp.hire_date,
                         summary=f"Hired as {emp.job_title}", changes={},
                         recorded_by_label=actor.label))
    audit.record(db, actor, action="employee.created", category="people",
                 entity_type="employee", entity_id=emp.id,
                 summary=f"Registered employee {emp.full_name} ({emp.employee_number})",
                 details={"job_title": emp.job_title, "status": emp.employment_status.value})
    emit(db, actor, "employee.created", employee=emp)
    if commit:
        db.commit()
        db.refresh(emp)
    return emp


def list_departments(db: Session, org_id: uuid.UUID) -> list[tuple[Department, int]]:
    counts = (
        select(Employee.department_id, func.count().label("n"))
        .where(Employee.organisation_id == org_id,
               Employee.employment_status != EmploymentStatus.TERMINATED)
        .group_by(Employee.department_id).subquery()
    )
    stmt = (
        select(Department, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.department_id == Department.id)
        .where(Department.organisation_id == org_id)
        .order_by(Department.name)
    )
    return [(d, n) for d, n in db.execute(stmt)]


def create_department(db: Session, actor: Actor, data: DepartmentCreate) -> Department:
    _ensure_in_org(db, Department, actor.organisation_id, data.parent_id, "Parent department")
    dept = Department(organisation_id=actor.organisation_id, **data.model_dump())
    db.add(dept)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("A department with this name or code already exists") from exc
    audit.record(db, actor, action="department.created", category="people",
                 entity_type="department", entity_id=dept.id,
                 summary=f"Created department {dept.name} ({dept.code})")
    db.commit()
    return dept
