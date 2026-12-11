import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.deps import Principal, require
from app.models.enums import EmploymentStatus
from app.schemas.common import Page
from app.schemas.governance import ApprovalRead
from app.schemas.people import (
    DepartmentCreate,
    DepartmentRead,
    DepartmentUpdate,
    EmergencyContactIn,
    EmergencyContactRead,
    EmployeeCreate,
    EmployeeDetail,
    EmployeeEventRead,
    EmployeeSensitive,
    EmployeeSummary,
    EmployeeUpdate,
    PositionCreate,
    PositionRead,
    PositionUpdate,
    TerminationCancel,
    TerminationRequest,
)
from app.services import lifecycle, people
from app.services.people import SortField

employees_router = APIRouter(prefix="/employees", tags=["employees"])
departments_router = APIRouter(prefix="/departments", tags=["departments"])


@employees_router.get("", response_model=Page[EmployeeSummary])
def list_employees(
    request: Request,
    q: str | None = Query(default=None, max_length=100),
    department_id: uuid.UUID | None = None,
    status_: EmploymentStatus | None = Query(default=None, alias="status"),
    sort: SortField = "last_name",
    direction: Literal["asc", "desc"] = "asc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    principal: Principal = Depends(require("employees.read")),
) -> Page[EmployeeSummary]:
    items, total = people.list_employees(
        request.state.db, principal.organisation_id, q=q, department_id=department_id,
        status=status_, sort=sort, direction=direction, page=page, page_size=page_size,
    )
    return Page(items=[EmployeeSummary.model_validate(e) for e in items], total=total,
                page=page, page_size=page_size)


@employees_router.get("/{employee_id}", response_model=EmployeeSensitive | EmployeeDetail)
def get_employee(
    employee_id: uuid.UUID, request: Request,
    principal: Principal = Depends(require("employees.read")),
) -> EmployeeDetail:
    emp = people.get_employee(request.state.db, principal.organisation_id, employee_id)
    if principal.can("employees.read_sensitive"):
        return EmployeeSensitive.model_validate(emp)
    return EmployeeDetail.model_validate(emp)


@employees_router.post("", response_model=EmployeeDetail, status_code=status.HTTP_201_CREATED)
def create_employee(
    payload: EmployeeCreate, request: Request,
    principal: Principal = Depends(require("employees.write")),
) -> EmployeeDetail:
    emp = people.create_employee(request.state.db, principal.actor, payload)
    return EmployeeDetail.model_validate(emp)


@departments_router.get("", response_model=list[DepartmentRead])
def list_departments(
    request: Request, principal: Principal = Depends(require("departments.read")),
) -> list[DepartmentRead]:
    rows = people.list_departments(request.state.db, principal.organisation_id)
    return [DepartmentRead.model_validate(d).model_copy(update={"employee_count": n})
            for d, n in rows]


@departments_router.post("", response_model=DepartmentRead, status_code=status.HTTP_201_CREATED)
def create_department(
    payload: DepartmentCreate, request: Request,
    principal: Principal = Depends(require("departments.write")),
) -> DepartmentRead:
    return DepartmentRead.model_validate(
        people.create_department(request.state.db, principal.actor, payload))




# --- Lifecycle, history, contacts ---------------------------------------------------------

@employees_router.patch("/{employee_id}", response_model=EmployeeSensitive | EmployeeDetail)
def update_employee(
    employee_id: uuid.UUID, payload: EmployeeUpdate, request: Request,
    principal: Principal = Depends(require("employees.write")),
) -> EmployeeDetail:
    emp = lifecycle.update_employee(request.state.db, principal.actor, principal.permissions,
                                    employee_id, payload)
    if principal.can("employees.read_sensitive"):
        return EmployeeSensitive.model_validate(emp)
    return EmployeeDetail.model_validate(emp)


@employees_router.post("/{employee_id}/termination", response_model=ApprovalRead,
                       status_code=status.HTTP_202_ACCEPTED)
def request_termination(
    employee_id: uuid.UUID, payload: TerminationRequest, request: Request,
    principal: Principal = Depends(require("employees.terminate")),
) -> ApprovalRead:
    """Creates a high-risk approval. Employment ends only when a person approves it."""
    approval = lifecycle.request_termination(request.state.db, principal.actor, employee_id,
                                             payload)
    return ApprovalRead.model_validate(approval)


@employees_router.post("/{employee_id}/termination/cancel", response_model=EmployeeDetail)
def cancel_termination(
    employee_id: uuid.UUID, payload: TerminationCancel, request: Request,
    principal: Principal = Depends(require("employees.terminate")),
) -> EmployeeDetail:
    """Withdraws a scheduled last day before employment has ended."""
    emp = lifecycle.cancel_scheduled_termination(request.state.db, principal.actor,
                                                 employee_id, payload.reason)
    return EmployeeDetail.model_validate(emp)


@employees_router.get("/{employee_id}/history", response_model=list[EmployeeEventRead])
def employee_history(
    employee_id: uuid.UUID, request: Request,
    principal: Principal = Depends(require("employees.read")),
) -> list[EmployeeEventRead]:
    return [EmployeeEventRead.model_validate(e) for e in
            lifecycle.employee_history(request.state.db, principal.organisation_id, employee_id)]


@employees_router.get("/{employee_id}/reports", response_model=list[EmployeeSummary])
def employee_reports(
    employee_id: uuid.UUID, request: Request,
    principal: Principal = Depends(require("employees.read")),
) -> list[EmployeeSummary]:
    return [EmployeeSummary.model_validate(e) for e in
            lifecycle.direct_reports(request.state.db, principal.organisation_id, employee_id)]


@employees_router.get("/{employee_id}/emergency-contacts",
                      response_model=list[EmergencyContactRead])
def list_emergency_contacts(
    employee_id: uuid.UUID, request: Request,
    principal: Principal = Depends(require("employees.read_sensitive")),
) -> list[EmergencyContactRead]:
    return [EmergencyContactRead.model_validate(c) for c in
            lifecycle.list_contacts(request.state.db, principal.organisation_id, employee_id)]


@employees_router.post("/{employee_id}/emergency-contacts", response_model=EmergencyContactRead,
                       status_code=status.HTTP_201_CREATED)
def add_emergency_contact(
    employee_id: uuid.UUID, payload: EmergencyContactIn, request: Request,
    principal: Principal = Depends(require("employees.read_sensitive", "employees.write")),
) -> EmergencyContactRead:
    return EmergencyContactRead.model_validate(
        lifecycle.add_contact(request.state.db, principal.actor, employee_id, payload))


@employees_router.put("/{employee_id}/emergency-contacts/{contact_id}",
                      response_model=EmergencyContactRead)
def update_emergency_contact(
    employee_id: uuid.UUID, contact_id: uuid.UUID, payload: EmergencyContactIn,
    request: Request,
    principal: Principal = Depends(require("employees.read_sensitive", "employees.write")),
) -> EmergencyContactRead:
    return EmergencyContactRead.model_validate(lifecycle.update_contact(
        request.state.db, principal.actor, employee_id, contact_id, payload))


@employees_router.delete("/{employee_id}/emergency-contacts/{contact_id}",
                         status_code=status.HTTP_204_NO_CONTENT)
def delete_emergency_contact(
    employee_id: uuid.UUID, contact_id: uuid.UUID, request: Request,
    principal: Principal = Depends(require("employees.read_sensitive", "employees.write")),
) -> None:
    lifecycle.delete_contact(request.state.db, principal.actor, employee_id, contact_id)


@departments_router.patch("/{department_id}", response_model=DepartmentRead)
def update_department(
    department_id: uuid.UUID, payload: DepartmentUpdate, request: Request,
    principal: Principal = Depends(require("departments.write")),
) -> DepartmentRead:
    return DepartmentRead.model_validate(
        lifecycle.update_department(request.state.db, principal.actor, department_id, payload))


positions_router = APIRouter(prefix="/positions", tags=["positions"])


@positions_router.get("", response_model=list[PositionRead])
def list_positions(request: Request,
                   principal: Principal = Depends(require("departments.read"))):
    return [PositionRead.model_validate(p).model_copy(update={"filled": n})
            for p, n in lifecycle.list_positions(request.state.db, principal.organisation_id)]


@positions_router.post("", response_model=PositionRead, status_code=status.HTTP_201_CREATED)
def create_position(payload: PositionCreate, request: Request,
                    principal: Principal = Depends(require("departments.write"))):
    return PositionRead.model_validate(
        lifecycle.create_position(request.state.db, principal.actor, payload))


@positions_router.patch("/{position_id}", response_model=PositionRead)
def update_position(position_id: uuid.UUID, payload: PositionUpdate, request: Request,
                    principal: Principal = Depends(require("departments.write"))):
    db = request.state.db
    pos = lifecycle.update_position(db, principal.actor, position_id, payload)
    filled = dict((p.id, n) for p, n in lifecycle.list_positions(db, principal.organisation_id))
    return PositionRead.model_validate(pos).model_copy(update={"filled": filled.get(pos.id, 0)})
