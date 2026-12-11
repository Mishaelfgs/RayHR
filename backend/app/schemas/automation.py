import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.enums import JobRunStatus, WorkflowRunStatus, WorkflowStepStatus, WorkflowTrigger
from app.schemas.common import ORMModel

# --- Definitions --------------------------------------------------------------------------

Operator = Literal["equals", "not_equals", "contains", "is_empty", "is_not_empty"]


class Condition(BaseModel):
    field: str = Field(max_length=60)
    op: Operator
    value: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _value_needed(self) -> "Condition":
        if self.op in ("equals", "not_equals", "contains") and not (self.value or "").strip():
            raise ValueError(f"A value is needed for '{self.field}'")
        return self


class Recipient(BaseModel):
    kind: Literal["employee", "manager", "role", "user"]
    role: str | None = Field(default=None, max_length=60)
    user_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _target(self) -> "Recipient":
        if self.kind == "role" and not self.role:
            raise ValueError("Choose a role")
        if self.kind == "user" and not self.user_id:
            raise ValueError("Choose a person")
        return self


class NotifyStep(BaseModel):
    type: Literal["notify"]
    recipients: list[Recipient] = Field(min_length=1, max_length=5)
    title: str = Field(min_length=2, max_length=200)
    body: str | None = Field(default=None, max_length=2000)
    link: str | None = Field(default=None, max_length=300)
    email: bool = False  # also send an email copy (subject to each person's preference)

    @field_validator("link")
    @classmethod
    def _internal(cls, v: str | None) -> str | None:
        if v and (not v.startswith("/") or v.startswith("//")):
            raise ValueError("Links must be pages inside RayHR, starting with /")
        return v or None


class ApprovalStep(BaseModel):
    type: Literal["request_approval"]
    title: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    approver: Literal["manager", "hr"]
    on_reject: Literal["stop", "continue"] = "stop"


class WaitStep(BaseModel):
    type: Literal["wait"]
    days: int = Field(default=0, ge=0, le=90)
    hours: int = Field(default=0, ge=0, le=23)

    @model_validator(mode="after")
    def _some(self) -> "WaitStep":
        if self.days == 0 and self.hours == 0:
            raise ValueError("A wait needs at least an hour")
        return self


class ConditionStep(BaseModel):
    type: Literal["condition"]
    conditions: list[Condition] = Field(min_length=1, max_length=5)
    match: Literal["all", "any"] = "all"


Step = Annotated[NotifyStep | ApprovalStep | WaitStep | ConditionStep,
                 Field(discriminator="type")]


class Schedule(BaseModel):
    frequency: Literal["daily", "weekly", "monthly"]
    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weekday: int | None = Field(default=None, ge=0, le=6, description="0 = Monday")
    day: int | None = Field(default=None, ge=1, le=28)

    @model_validator(mode="after")
    def _parts(self) -> "Schedule":
        if self.frequency == "weekly" and self.weekday is None:
            raise ValueError("Choose a day of the week")
        if self.frequency == "monthly" and self.day is None:
            raise ValueError("Choose a day of the month")
        return self


class WorkflowInput(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    trigger_type: WorkflowTrigger
    trigger_event: str | None = Field(default=None, max_length=60)
    schedule: Schedule | None = None
    conditions: list[Condition] = Field(default_factory=list, max_length=5)
    steps: list[Step] = Field(min_length=1, max_length=10)
    max_attempts: int = Field(default=3, ge=1, le=5)


# --- Reads -------------------------------------------------------------------------------

class WorkflowRead(ORMModel):
    id: uuid.UUID
    name: str
    description: str | None
    trigger_type: WorkflowTrigger
    trigger_event: str | None
    schedule: dict | None
    conditions: list[dict]
    steps: list[dict]
    is_active: bool
    version: int
    max_attempts: int
    next_run_at: datetime | None
    created_at: datetime
    updated_at: datetime
    updated_by_name: str | None = None
    runs_total: int = 0
    last_run_at: datetime | None = None
    last_run_status: WorkflowRunStatus | None = None
    needs_employee: bool = False
    can_delete: bool = False


class StepRunRead(ORMModel):
    id: uuid.UUID
    step_index: int
    step_type: str
    attempt: int
    status: WorkflowStepStatus
    summary: str
    output: dict
    error: str | None
    started_at: datetime
    finished_at: datetime | None


class RunRead(ORMModel):
    id: uuid.UUID
    workflow_id: uuid.UUID
    workflow_name: str = ""
    workflow_version: int
    trigger: WorkflowTrigger
    status: WorkflowRunStatus
    current_step: int
    step_count: int = 0
    attempts: int
    next_attempt_at: datetime | None
    waiting_approval_id: uuid.UUID | None
    last_error: str | None
    outcome: str | None
    subject: str | None = None
    started_by_name: str | None = None
    created_at: datetime
    finished_at: datetime | None


class RunDetail(RunRead):
    definition: dict
    context: dict
    steps: list[StepRunRead] = []


class ManualRunInput(BaseModel):
    employee_id: uuid.UUID | None = None


class CancelRunInput(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class FieldInfo(BaseModel):
    key: str
    label: str


class EventInfo(BaseModel):
    key: str
    label: str
    description: str
    has_employee: bool
    fields: list[FieldInfo]


class Option(BaseModel):
    key: str
    label: str


class Catalogue(BaseModel):
    events: list[EventInfo]
    common_fields: list[FieldInfo]
    manual_fields: list[FieldInfo]
    step_types: list[Option]
    recipients: list[Option]
    roles: list[Option]
    approvers: list[Option]
    operators: list[Option]
    templates: list[dict]


class AutomationSummary(BaseModel):
    active_workflows: int
    runs_7d: int
    completed_7d: int
    failed_7d: int
    waiting: int
    queued: int
    next_scheduled_at: datetime | None
    stalled: int = Field(description="Runs due more than 2 minutes ago that no worker picked up")
    worker_last_seen_at: datetime | None = Field(
        description="When any automation worker last finished a pass; null if none has run")
    jobs_failed: int = Field(description="Scheduled job runs that failed and await a retry")
    email_mode: Literal["smtp", "log", "not_configured"]
    emails_sent_7d: int
    emails_failed_7d: int


class JobRunRead(ORMModel):
    id: uuid.UUID
    job_key: str
    period: str
    status: JobRunStatus
    attempts: int
    started_at: datetime
    finished_at: datetime | None
    next_attempt_at: datetime | None
    summary: str | None
    details: dict
    error: str | None


class JobInfo(BaseModel):
    key: str
    label: str
    description: str
    cadence: str
    last_run: JobRunRead | None
