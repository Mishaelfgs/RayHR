import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field, model_validator

from app.models.enums import CycleStatus, GoalStatus, ReviewStatus
from app.schemas.common import ORMModel
from app.schemas.people import EmployeeRef

# ---- Cycles -----------------------------------------------------------------------------


def check_cycle_dates(starts_on: date | None, ends_on: date | None, self_due: date | None,
                 manager_due: date | None) -> None:
    if starts_on and ends_on and ends_on < starts_on:
        raise ValueError("The cycle must end on or after its start date")
    if self_due and manager_due and manager_due < self_due:
        raise ValueError("The manager review deadline can't be before the self-assessment deadline")


class CycleCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    starts_on: date
    ends_on: date
    self_review_due: date | None = None
    manager_review_due: date | None = None

    @model_validator(mode="after")
    def _dates(self):
        check_cycle_dates(self.starts_on, self.ends_on, self.self_review_due,
                          self.manager_review_due)
        return self


class CycleUpdate(BaseModel):
    """Only fields that are sent change. Period dates can change only while in draft."""

    name: str | None = Field(default=None, min_length=2, max_length=120)
    starts_on: date | None = None
    ends_on: date | None = None
    self_review_due: date | None = None
    manager_review_due: date | None = None


class CycleMini(ORMModel):
    id: uuid.UUID
    name: str
    status: CycleStatus
    starts_on: date
    ends_on: date


class CycleRead(ORMModel):
    id: uuid.UUID
    name: str
    status: CycleStatus
    starts_on: date
    ends_on: date
    self_review_due: date | None
    manager_review_due: date | None
    activated_at: datetime | None
    closed_at: datetime | None
    created_at: datetime
    # Derived
    reviews_total: int = 0
    by_status: dict[str, int] = {}
    ratings: dict[str, int] | None = Field(
        default=None, description="Count of submitted ratings 1-5; performance.manage only")


class SyncResult(BaseModel):
    created: int
    cycle: CycleRead


# ---- Reviews ----------------------------------------------------------------------------


class SelfAssessmentInput(BaseModel):
    text: str | None = Field(default=None, max_length=10000)
    self_rating: int | None = Field(default=None, ge=1, le=5)
    submit: bool = False

    @model_validator(mode="after")
    def _complete(self):
        if self.submit and not (self.text or "").strip():
            raise ValueError("Write your self-assessment before submitting it")
        return self


class ManagerAssessmentInput(BaseModel):
    text: str | None = Field(default=None, max_length=10000)
    rating: int | None = Field(default=None, ge=1, le=5)
    submit: bool = False

    @model_validator(mode="after")
    def _complete(self):
        if self.submit and (not (self.text or "").strip() or self.rating is None):
            raise ValueError("A submitted review needs both a written assessment and a rating")
        return self


class AcknowledgeInput(BaseModel):
    comment: str | None = Field(default=None, max_length=4000)


class ReasonInput(BaseModel):
    note: str = Field(min_length=3, max_length=4000)


class ReassignInput(BaseModel):
    reviewer_id: uuid.UUID
    note: str | None = Field(default=None, max_length=4000)


class ReviewRead(ORMModel):
    id: uuid.UUID
    cycle: CycleMini
    employee: EmployeeRef
    reviewer: EmployeeRef | None
    status: ReviewStatus
    self_assessment: str | None
    self_rating: int | None
    self_submitted_at: datetime | None
    manager_assessment: str | None
    rating: int | None
    manager_submitted_at: datetime | None
    employee_comment: str | None
    acknowledged_at: datetime | None
    created_at: datetime
    updated_at: datetime
    # Derived for the caller
    viewer: str = Field(default="hr", description="employee | reviewer | hr")
    can_edit_self: bool = False
    can_edit_manager: bool = False
    can_acknowledge: bool = False
    can_reopen: bool = False
    can_skip_self: bool = False
    can_reassign: bool = False


class ReviewEventRead(ORMModel):
    id: uuid.UUID
    kind: str
    from_status: str | None
    to_status: str | None
    note: str | None
    recorded_by_label: str
    recorded_at: datetime


# ---- Goals ------------------------------------------------------------------------------


class GoalCreate(BaseModel):
    employee_id: uuid.UUID | None = Field(default=None, description="Defaults to yourself")
    cycle_id: uuid.UUID | None = None
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    due_date: date | None = None


class GoalUpdate(BaseModel):
    cycle_id: uuid.UUID | None = None
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    due_date: date | None = None


class CheckInCreate(BaseModel):
    progress: int = Field(ge=0, le=100)
    status: GoalStatus
    note: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def _rules(self):
        if self.status == GoalStatus.COMPLETED and self.progress != 100:
            raise ValueError("A completed goal is at 100% progress")
        if self.status == GoalStatus.CANCELLED and not (self.note or "").strip():
            raise ValueError("Say why the goal is being cancelled")
        return self


class GoalRead(ORMModel):
    id: uuid.UUID
    employee: EmployeeRef
    cycle: CycleMini | None
    title: str
    description: str | None
    due_date: date | None
    status: GoalStatus
    progress: int
    created_at: datetime
    updated_at: datetime
    can_edit: bool = False


class CheckInRead(ORMModel):
    id: uuid.UUID
    progress: int
    status: GoalStatus
    note: str | None
    recorded_by_label: str
    recorded_at: datetime


# ---- Summary ----------------------------------------------------------------------------


class ReviewBrief(BaseModel):
    id: uuid.UUID
    status: ReviewStatus
    cycle_name: str


class PerformanceSummary(BaseModel):
    active_cycle: CycleMini | None
    my_review: ReviewBrief | None
    reviews_to_write: int
    reviews_to_acknowledge: int
    open_goals: int
    team_open_goals: int
    goals_at_risk: int
