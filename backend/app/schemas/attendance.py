import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field, model_validator

from app.models.enums import AttendanceSource, CorrectionStatus
from app.schemas.common import ORMModel
from app.schemas.people import EmployeeRef


class ClockIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class ClockOut(BaseModel):
    break_minutes: int = Field(default=0, ge=0, le=720)
    note: str | None = Field(default=None, max_length=500)


class _Times(BaseModel):
    clock_in: datetime
    clock_out: datetime
    break_minutes: int = Field(default=0, ge=0, le=720)

    @model_validator(mode="after")
    def _order(self):
        if self.clock_in.tzinfo is None or self.clock_out.tzinfo is None:
            raise ValueError("Times must include a timezone offset")
        if self.clock_out <= self.clock_in:
            raise ValueError("Clock-out must be after clock-in")
        if (self.clock_out - self.clock_in).total_seconds() / 60 <= self.break_minutes:
            raise ValueError("The break is longer than the time worked")
        return self


class ManualRecord(_Times):
    employee_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=1000)


class RecordUpdate(_Times):
    reason: str = Field(min_length=3, max_length=1000)


class ReasonInput(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class CorrectionCreate(_Times):
    record_id: uuid.UUID | None = Field(default=None,
                                        description="The record to fix; omit to add a missing one")
    reason: str = Field(min_length=3, max_length=1000)


class RecordRead(ORMModel):
    id: uuid.UUID
    employee: EmployeeRef
    work_date: date
    clock_in: datetime
    clock_out: datetime | None
    break_minutes: int
    worked_minutes: int | None
    source: AttendanceSource
    note: str | None
    created_at: datetime
    updated_at: datetime


class CorrectionRead(ORMModel):
    id: uuid.UUID
    employee: EmployeeRef
    record_id: uuid.UUID | None
    work_date: date
    clock_in: datetime
    clock_out: datetime
    break_minutes: int
    reason: str
    status: CorrectionStatus
    approval_id: uuid.UUID | None
    decision_note: str | None
    previous: dict | None
    created_at: datetime
    can_cancel: bool = False


class MyStatus(BaseModel):
    linked: bool = Field(description="Whether your account is linked to an employee record")
    timezone: str
    today: date
    open_record: RecordRead | None
    today_minutes: int = Field(description="Completed time today, excluding the open record")
    week_minutes: int = Field(description="Completed time Monday to today")
    max_shift_hours: int


class TimesheetDay(BaseModel):
    date: date
    kind: str = Field(description="worked | leave | holiday | weekend | absent | future | "
                                  "not_employed | not_tracked")
    minutes: int
    records: list[RecordRead]
    leave: str | None = None
    holiday: str | None = None


class Timesheet(BaseModel):
    employee: EmployeeRef
    start: date
    end: date
    days: list[TimesheetDay]
    total_minutes: int
    days_worked: int
    days_absent: int


class AbsenceRow(BaseModel):
    employee: EmployeeRef
    date: date


class AbsenceReport(BaseModel):
    start: date
    end: date
    tracking_from: date | None
    rows: list[AbsenceRow]
    employees_checked: int


class AttendanceSettings(BaseModel):
    tracking_from: date | None = Field(
        default=None, description="Absence reports only cover working days from this date")
