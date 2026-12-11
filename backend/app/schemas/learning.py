import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.models.enums import AssignmentSource, AssignmentStatus, CourseDelivery
from app.schemas.common import ORMModel
from app.schemas.people import EmployeeRef

# ---- Courses ------------------------------------------------------------------------------


def _clean_url(v: str | None) -> str | None:
    if v is None or not v.strip():
        return None
    v = v.strip()
    if not v.lower().startswith(("https://", "http://")):
        raise ValueError("The link must start with https:// or http://")
    return v


class CourseBase(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    category: str | None = Field(default=None, max_length=60)
    delivery: CourseDelivery
    provider: str | None = Field(default=None, max_length=120)
    url: str | None = Field(default=None, max_length=500)
    duration_minutes: int | None = Field(default=None, ge=1, le=100_000)
    validity_months: int | None = Field(default=None, ge=1, le=120)
    verification_required: bool = False
    self_enrol: bool = True
    mandatory: bool = False
    mandatory_department_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    due_days: int = Field(default=30, ge=1, le=365)

    _url = field_validator("url")(classmethod(lambda cls, v: _clean_url(v)))


class CourseCreate(CourseBase):
    code: str = Field(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9][A-Za-z0-9_\-.]*$")


class CourseUpdate(CourseBase):
    """A full replacement of the editable fields. The code never changes."""


class CourseRead(ORMModel):
    id: uuid.UUID
    code: str
    title: str
    description: str | None
    category: str | None
    delivery: CourseDelivery
    provider: str | None
    url: str | None
    duration_minutes: int | None
    validity_months: int | None
    verification_required: bool
    self_enrol: bool
    mandatory: bool
    mandatory_department_ids: list[uuid.UUID]
    due_days: int
    is_active: bool
    created_at: datetime
    # Filled in per viewer.
    my_assignment_id: uuid.UUID | None = None
    my_status: AssignmentStatus | None = None
    can_enrol: bool = False
    open_assignments: int = 0
    completions: int = 0


class CourseMini(ORMModel):
    id: uuid.UUID
    code: str
    title: str
    delivery: CourseDelivery
    duration_minutes: int | None
    validity_months: int | None
    verification_required: bool
    url: str | None
    is_active: bool


# ---- Assignments --------------------------------------------------------------------------

class AssignInput(BaseModel):
    course_id: uuid.UUID
    employee_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    due_date: date | None = None
    note: str | None = Field(default=None, max_length=1000)


class EnrolInput(BaseModel):
    due_date: date | None = None


class CompleteInput(BaseModel):
    completed_on: date
    note: str | None = Field(default=None, max_length=2000)


class VerifyInput(BaseModel):
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=2000)


class ReasonInput(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class RecordCompletionInput(BaseModel):
    """HR records a completion that happened outside RayHR, e.g. an external certificate."""

    course_id: uuid.UUID
    employee_id: uuid.UUID
    completed_on: date
    note: str = Field(min_length=3, max_length=2000)


class AssignmentRead(ORMModel):
    id: uuid.UUID
    employee: EmployeeRef
    course: CourseMini
    source: AssignmentSource
    status: AssignmentStatus
    due_date: date | None
    note: str | None
    started_at: datetime | None
    submitted_at: datetime | None
    completed_on: date | None
    completion_note: str | None
    expires_on: date | None
    verified_at: datetime | None
    decision_note: str | None
    cancelled_reason: str | None
    created_at: datetime
    # Filled in per viewer.
    assigned_by: str | None = None
    verified_by: str | None = None
    overdue: bool = False
    expired: bool = False
    can_progress: bool = False
    can_verify: bool = False
    can_cancel: bool = False


class SkippedAssignment(BaseModel):
    employee: EmployeeRef
    reason: str


class AssignResult(BaseModel):
    created: list[AssignmentRead]
    skipped: list[SkippedAssignment]


# ---- Compliance and summary ---------------------------------------------------------------

ComplianceState = Literal["compliant", "expiring", "assigned", "overdue", "expired", "missing"]


class ComplianceItem(BaseModel):
    employee: EmployeeRef
    state: ComplianceState
    due_date: date | None = None
    expires_on: date | None = None
    assignment_id: uuid.UUID | None = None


class CourseCompliance(BaseModel):
    course: CourseMini
    audience: int
    counts: dict[str, int]
    items: list[ComplianceItem]  # everyone not compliant


class ComplianceReport(BaseModel):
    today: date
    expiring_within_days: int
    courses: list[CourseCompliance]


class LearningSummary(BaseModel):
    today: date
    linked: bool
    open: int = 0
    overdue: int = 0
    awaiting_verification: int = 0
    completed: int = 0
    expiring_soon: int = 0
    team_to_verify: int = 0
    team_overdue: int = 0
