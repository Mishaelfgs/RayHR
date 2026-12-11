import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field, model_validator

from app.models.enums import LeaveAccrual, LeaveAdjustmentKind, LeaveRequestStatus
from app.schemas.common import ORMModel
from app.schemas.governance import UserRef


class LeaveTypeRead(ORMModel):
    id: uuid.UUID
    code: str
    name: str
    description: str | None
    annual_entitlement_days: float
    tracks_balance: bool
    is_paid: bool
    requires_approval: bool
    is_active: bool
    colour: str | None
    accrual: LeaveAccrual
    carry_over_max_days: float
    carry_over_expiry_month: int | None


class LeaveTypeCreate(BaseModel):
    code: str = Field(min_length=1, max_length=20, pattern=r"^[A-Z0-9_\-]+$")
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    annual_entitlement_days: float = Field(ge=0, le=366, multiple_of=0.5)
    tracks_balance: bool = True
    is_paid: bool = True
    requires_approval: bool = True
    colour: str | None = Field(default=None, max_length=20)
    accrual: LeaveAccrual = LeaveAccrual.UPFRONT
    carry_over_max_days: float = Field(default=0, ge=0, le=366, multiple_of=0.5)
    carry_over_expiry_month: int | None = Field(default=None, ge=1, le=12)


class LeaveTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    annual_entitlement_days: float | None = Field(default=None, ge=0, le=366, multiple_of=0.5)
    requires_approval: bool | None = None
    is_active: bool | None = None
    colour: str | None = Field(default=None, max_length=20)
    accrual: LeaveAccrual | None = None
    carry_over_max_days: float | None = Field(default=None, ge=0, le=366, multiple_of=0.5)
    carry_over_expiry_month: int | None = Field(default=None, ge=1, le=12)


class HolidayRead(ORMModel):
    id: uuid.UUID
    holiday_date: date
    name: str


class HolidayCreate(BaseModel):
    holiday_date: date
    name: str = Field(min_length=1, max_length=120)


class LeaveRequestCreate(BaseModel):
    employee_id: uuid.UUID | None = Field(
        default=None, description="Defaults to the caller's own employee record")
    leave_type_id: uuid.UUID
    start_date: date
    end_date: date
    half_day: bool = False
    reason: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _dates(self) -> "LeaveRequestCreate":
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        if self.half_day and self.start_date != self.end_date:
            raise ValueError("A half day must start and end on the same date")
        if self.start_date.year != self.end_date.year:
            raise ValueError("Requests cannot span calendar years; submit one per year")
        return self


class EmployeeMini(ORMModel):
    id: uuid.UUID
    full_name: str
    employee_number: str


class LeaveTypeMini(ORMModel):
    id: uuid.UUID
    code: str
    name: str
    colour: str | None


class LeaveRequestRead(ORMModel):
    id: uuid.UUID
    employee: EmployeeMini
    leave_type: LeaveTypeMini
    start_date: date
    end_date: date
    half_day: bool
    days: float
    reason: str | None
    status: LeaveRequestStatus
    approval_id: uuid.UUID | None
    decision_note: str | None
    created_at: datetime
    can_cancel: bool = False


class LeaveBalance(BaseModel):
    leave_type: LeaveTypeMini
    year: int
    tracks_balance: bool
    accrual: LeaveAccrual
    entitlement: float | None = Field(description="The whole year's pro-rated entitlement")
    accrued: float | None = Field(
        description="Entitlement earned so far: the whole entitlement for upfront types")
    adjustments: float
    taken: float
    pending: float
    available: float | None


class LeavePreview(BaseModel):
    days: float
    working_dates: list[date]
    excluded_holidays: list[HolidayRead]
    balance_before: float | None
    balance_after: float | None
    approver: UserRef | None
    requires_approval: bool
    problems: list[str]


class AdjustmentCreate(BaseModel):
    employee_id: uuid.UUID
    leave_type_id: uuid.UUID
    year: int = Field(ge=2000, le=2100)
    days: float = Field(ge=-366, le=366, multiple_of=0.5)
    reason: str = Field(min_length=3, max_length=2000)

    @model_validator(mode="after")
    def _non_zero(self) -> "AdjustmentCreate":
        if self.days == 0:
            raise ValueError("days must not be zero")
        return self


class AdjustmentRead(ORMModel):
    id: uuid.UUID
    leave_type_id: uuid.UUID
    year: int
    days: float
    reason: str
    kind: LeaveAdjustmentKind
    created_by_label: str
    created_at: datetime
