import uuid
from datetime import date, datetime
from typing import Literal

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


# --- Custom reports: what to keep from a standard report, checked by report_builder -------

FilterOp = Literal["is", "is_not", "contains", "eq", "ne", "gt", "ge", "lt", "le",
                   "on_or_after", "on_or_before", "last_days", "next_days", "empty",
                   "not_empty"]


class ReportFilter(BaseModel):
    column: str = Field(max_length=40)
    op: FilterOp
    # Text tests take a list of values ("is", "is not") or one text ("contains"); number
    # tests a number; date tests a date or a number of days. "Is empty" takes none.
    value: list[str] | int | float | str | None = Field(default=None)

    @field_validator("value")
    @classmethod
    def _size(cls, v):
        if isinstance(v, list) and len(v) > 50:
            raise ValueError("Give at most 50 values")
        if isinstance(v, str) and len(v) > 200:
            raise ValueError("Give at most 200 characters")
        return v


class ReportSort(BaseModel):
    column: str = Field(max_length=60)
    descending: bool = False


class ReportGroup(BaseModel):
    column: str = Field(max_length=40)
    by: Literal["value", "month", "year"] = "value"


class ReportTotal(BaseModel):
    column: str = Field(max_length=40)
    fn: Literal["sum", "avg", "min", "max"]


class CustomSpec(BaseModel):
    columns: list[str] = Field(default_factory=list, max_length=40)
    filters: list[ReportFilter] = Field(default_factory=list, max_length=10)
    sort: list[ReportSort] = Field(default_factory=list, max_length=3)
    group_by: list[ReportGroup] = Field(default_factory=list, max_length=2)
    totals: list[ReportTotal] = Field(default_factory=list, max_length=10)


class Ref(BaseModel):
    id: uuid.UUID
    name: str


class CustomReportInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    report_key: str = Field(max_length=40)
    spec: CustomSpec
    params: ReportParams = Field(default_factory=ReportParams)
    shared: bool = False

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Give the report a name")
        return v

    @field_validator("description")
    @classmethod
    def _description(cls, v: str | None) -> str | None:
        return (v or "").strip() or None


class CustomReportRead(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    report_key: str
    report_name: str
    spec: CustomSpec
    params: dict
    shared: bool
    owner: Ref | None
    can_edit: bool
    schedules: list[Ref]  # schedules that run it, which stop it being deleted
    created_at: datetime
    updated_at: datetime


class RunInput(BaseModel):
    report_key: str = Field(max_length=40)
    format: ReportFormat = ReportFormat.CSV
    params: ReportParams = Field(default_factory=ReportParams)
    custom_report_id: uuid.UUID | None = None  # run a saved custom report
    spec: CustomSpec | None = None  # preview a custom report before saving it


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
    custom_report: Ref | None = None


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
    custom_report_id: uuid.UUID | None = None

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
    custom_report: Ref | None = None
