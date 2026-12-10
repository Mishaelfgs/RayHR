import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.deps import Principal, require
from app.models.enums import EmploymentStatus
from app.schemas.common import Page
from app.schemas.people import (
    DepartmentCreate,
    DepartmentRead,
    EmployeeCreate,
    EmployeeDetail,
    EmployeeSensitive,
    EmployeeSummary,
)
from app.services import people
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


