import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.enums import ReportFormat, ReportFrequency, ReportRunStatus


class ReportColumn(BaseModel):
    key: str
    label: str
    kind: str


class PeriodOption(BaseModel):
    key: str
    label: str


class ReportDefinition(BaseModel):
    key: str
    name: str
    description: str
    permission: str
    columns: list[ReportColumn]
    default_period: str | None  # None: the report is as of today
    periods: list[PeriodOption]
    max_days: int | None
    department: bool
    former: bool
    notes: list[str]


class ReportParams(BaseModel):
    period: str | None = None
    start: date | None = None
    end: date | None = None
    department_id: uuid.UUID | None = None
    include_former: bool = False


class RunInput(BaseModel):
    report_key: str = Field(max_length=40)
    format: ReportFormat = ReportFormat.CSV
    params: ReportParams = Field(default_factory=ReportParams)


class ReportPreview(BaseModel):
    title: str
    columns: list[ReportColumn]
    rows: list[list]
    total_rows: int
    period_start: date | None
    period_end: date | None
    as_of: date


class PersonRef(BaseModel):
    id: uuid.UUID
    name: str


class RunRead(BaseModel):
    id: uuid.UUID
    report_key: str
    report_name: str
    title: str
    params: dict
    period_start: date | None
    period_end: date | None
    format: ReportFormat
    status: ReportRunStatus
    row_count: int
    filename: str | None
    size_bytes: int
    error: str | None
    requested_by: PersonRef | None
    schedule: PersonRef | None  # the schedule's id and name
    delivered_to: list[str]
    created_at: datetime
    expires_at: datetime | None
    can_download: bool


class Recipient(BaseModel):
    id: uuid.UUID
    name: str
    email: str


class ScheduleInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    report_key: str = Field(max_length=40)
    format: ReportFormat = ReportFormat.XLSX
    params: ReportParams = Field(default_factory=ReportParams)
    frequency: ReportFrequency
    weekday: int | None = Field(default=None, ge=0, le=6)
    day_of_month: int | None = Field(default=None, ge=1, le=28)
    hour: int = Field(default=7, ge=0, le=23)
    recipient_user_ids: list[uuid.UUID] = Field(min_length=1, max_length=25)
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Give the schedule a name")
        return v

    @model_validator(mode="after")
    def _day(self) -> "ScheduleInput":
        if self.frequency == ReportFrequency.WEEKLY:
            if self.weekday is None:
                raise ValueError("Choose the day of the week it runs on")
            self.day_of_month = None
        else:
            if self.day_of_month is None:
                raise ValueError("Choose the day of the month it runs on (1 to 28)")
            self.weekday = None
        self.recipient_user_ids = list(dict.fromkeys(self.recipient_user_ids))
        return self


class ScheduleRead(BaseModel):
    id: uuid.UUID
    name: str
    report_key: str
    report_name: str
    format: ReportFormat
    params: dict
    frequency: ReportFrequency
    weekday: int | None
    day_of_month: int | None
    hour: int
    timezone: str
    recipients: list[Recipient]
    owner: PersonRef | None
    is_active: bool
    paused_reason: str | None
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_run: RunRead | None
    created_at: datetime
