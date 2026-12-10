import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.api.deps import Principal, get_principal, require
from app.models.enums import LeaveRequestStatus
from app.schemas.common import Page
from app.schemas.leave import (
    AdjustmentCreate,
    AdjustmentRead,
    HolidayCreate,
    HolidayRead,
    LeaveBalance,
    LeavePreview,
    LeaveRequestCreate,
    LeaveRequestRead,
    LeaveTypeCreate,
    LeaveTypeRead,
    LeaveTypeUpdate,
)
from app.services import leave

router = APIRouter(prefix="/leave", tags=["leave"])


def _out(req, my_emp, principal: Principal) -> LeaveRequestRead:
    return LeaveRequestRead.model_validate(req).model_copy(
        update={"can_cancel": leave.can_cancel(req, my_emp, principal.permissions)})


@router.get("/types", response_model=list[LeaveTypeRead])
def list_types(request: Request, include_inactive: bool = False,
               principal: Principal = Depends(get_principal)):
    return leave.list_types(request.state.db, principal.organisation_id,
                            include_inactive and principal.can("leave.manage"))


@router.post("/types", response_model=LeaveTypeRead, status_code=status.HTTP_201_CREATED)
def create_type(payload: LeaveTypeCreate, request: Request,
                principal: Principal = Depends(require("leave.manage"))):
    return leave.create_type(request.state.db, principal.actor, payload)


@router.patch("/types/{type_id}", response_model=LeaveTypeRead)
def update_type(type_id: uuid.UUID, payload: LeaveTypeUpdate, request: Request,
                principal: Principal = Depends(require("leave.manage"))):
    return leave.update_type(request.state.db, principal.actor, type_id, payload)


@router.get("/holidays", response_model=list[HolidayRead])
def list_holidays(request: Request, year: int = Query(default_factory=lambda: date.today().year,
                                                       ge=2000, le=2100),
                  principal: Principal = Depends(get_principal)):
    return leave.list_holidays(request.state.db, principal.organisation_id, year)


@router.post("/holidays", response_model=HolidayRead, status_code=status.HTTP_201_CREATED)
def add_holiday(payload: HolidayCreate, request: Request,
                principal: Principal = Depends(require("leave.manage"))):
    return leave.add_holiday(request.state.db, principal.actor, payload)


@router.delete("/holidays/{holiday_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_holiday(holiday_id: uuid.UUID, request: Request,
                   principal: Principal = Depends(require("leave.manage"))) -> None:
    leave.delete_holiday(request.state.db, principal.actor, holiday_id)


@router.get("/balances", response_model=list[LeaveBalance])
def balances(request: Request, employee_id: uuid.UUID | None = None,
             year: int = Query(default_factory=lambda: date.today().year, ge=2000, le=2100),
             principal: Principal = Depends(get_principal)):
    db = request.state.db
    target = employee_id or leave.caller_employee_id(db, principal.actor)
    if target is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail="Your account is not linked to an employee record")
    if not leave.can_view_employee(db, principal.actor, principal.permissions, target):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Employee not found")
    return leave.balances_for(db, principal.organisation_id, target, year)


@router.post("/requests/preview", response_model=LeavePreview)
def preview_request(payload: LeaveRequestCreate, request: Request,
                    principal: Principal = Depends(get_principal)):
    """Computes working days, balance impact and approver without saving anything."""
    return leave.preview(request.state.db, principal.actor, principal.permissions, payload)


@router.post("/requests", response_model=LeaveRequestRead, status_code=status.HTTP_201_CREATED)
def submit_request(payload: LeaveRequestCreate, request: Request,
                   principal: Principal = Depends(get_principal)):
    db = request.state.db
    req = leave.submit_request(db, principal.actor, principal.permissions, payload)
    return _out(req, leave.caller_employee_id(db, principal.actor), principal)


@router.get("/requests", response_model=Page[LeaveRequestRead])
def list_requests(
    request: Request,
    status_: LeaveRequestStatus | None = Query(default=None, alias="status"),
    employee_id: uuid.UUID | None = None, year: int | None = Query(default=None, ge=2000, le=2100),
    page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100),
    principal: Principal = Depends(get_principal),
):
    db = request.state.db
    items, total = leave.list_requests(db, principal.actor, principal.permissions,
                                       status=status_, employee_id=employee_id, year=year,
                                       page=page, page_size=page_size)
    me = leave.caller_employee_id(db, principal.actor)
    return Page(items=[_out(r, me, principal) for r in items], total=total, page=page,
                page_size=page_size)


@router.post("/requests/{request_id}/cancel", response_model=LeaveRequestRead)
def cancel_request(request_id: uuid.UUID, request: Request,
                   principal: Principal = Depends(get_principal)):
    db = request.state.db
    req = leave.cancel_request(db, principal.actor, principal.permissions, request_id)
    return _out(req, leave.caller_employee_id(db, principal.actor), principal)


@router.post("/adjustments", response_model=AdjustmentRead, status_code=status.HTTP_201_CREATED)
def add_adjustment(payload: AdjustmentCreate, request: Request,
                   principal: Principal = Depends(require("leave.manage"))):
    return leave.add_adjustment(request.state.db, principal.actor, payload)


@router.get("/adjustments", response_model=list[AdjustmentRead])
def list_adjustments(request: Request, employee_id: uuid.UUID,
                     year: int = Query(default_factory=lambda: date.today().year,
                                       ge=2000, le=2100),
                     principal: Principal = Depends(require("leave.read_all"))):
    return leave.list_adjustments(request.state.db, principal.organisation_id, employee_id, year)
