import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.models.enums import (
    ApplicationStage,
    CandidateSource,
    EmploymentType,
    RequisitionStatus,
    VacancyStatus,
)
from app.schemas.common import ORMModel
from app.schemas.governance import UserRef
from app.schemas.people import DepartmentRef, EmployeeRef

# ---- Requisitions -----------------------------------------------------------------------


class RequisitionCreate(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    department_id: uuid.UUID | None = None
    position_id: uuid.UUID | None = None
    hiring_manager_id: uuid.UUID | None = Field(
        default=None, description="Defaults to the requester's own employee record")
    headcount: int = Field(default=1, ge=1, le=500)
    employment_type: EmploymentType = EmploymentType.FULL_TIME
    location: str | None = Field(default=None, max_length=120)
    justification: str = Field(min_length=10, max_length=4000)
    salary_min: float | None = Field(default=None, ge=0, le=10_000_000)
    salary_max: float | None = Field(default=None, ge=0, le=10_000_000)
    salary_currency: str = Field(default="GBP", pattern=r"^[A-Z]{3}$")
    target_start_date: date | None = None

    @model_validator(mode="after")
    def _salary(self) -> "RequisitionCreate":
        if self.salary_min is not None and self.salary_max is not None \
                and self.salary_max < self.salary_min:
            raise ValueError("salary_max must be at least salary_min")
        return self


class RequisitionRead(ORMModel):
    id: uuid.UUID
    reference: str
    title: str
    department: DepartmentRef | None
    position_id: uuid.UUID | None
    hiring_manager: EmployeeRef | None
    headcount: int
    employment_type: EmploymentType
    location: str | None
    justification: str
    salary_min: float | None
    salary_max: float | None
    salary_currency: str
    target_start_date: date | None
    status: RequisitionStatus
    requested_by: UserRef | None
    approval_id: uuid.UUID | None
    decision_note: str | None
    created_at: datetime
    # Derived
    hired: int = 0
    vacancy_id: uuid.UUID | None = None
    can_cancel: bool = False


class CancelRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)


# ---- Vacancies --------------------------------------------------------------------------


class VacancyCreate(BaseModel):
    requisition_id: uuid.UUID
    title: str | None = Field(default=None, min_length=2, max_length=160,
                              description="Defaults to the requisition title")
    description: str = Field(min_length=20, max_length=20000)
    requirements: str | None = Field(default=None, max_length=20000)
    location: str | None = Field(default=None, max_length=120)
    closes_on: date | None = None


class VacancyUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, min_length=20, max_length=20000)
    requirements: str | None = Field(default=None, max_length=20000)
    location: str | None = Field(default=None, max_length=120)
    closes_on: date | None = None


class VacancyStatusChange(BaseModel):
    action: str = Field(pattern=r"^(open|close)$")


class RequisitionMini(ORMModel):
    id: uuid.UUID
    reference: str
    title: str
    headcount: int
    status: RequisitionStatus
    hiring_manager: EmployeeRef | None
    department: DepartmentRef | None


class VacancyRead(ORMModel):
    id: uuid.UUID
    requisition: RequisitionMini
    title: str
    description: str
    requirements: str | None
    location: str | None
    status: VacancyStatus
    opened_at: datetime | None
    closes_on: date | None
    closed_at: datetime | None
    created_at: datetime
    # Derived
    stage_counts: dict[str, int] = Field(default_factory=dict)
    hired: int = 0
    can_manage: bool = False


# ---- Candidates ------------------------------------------------------------------------


def _profile_url(v: str | None) -> str | None:
    if v and not v.lower().startswith(("https://", "http://")):
        raise ValueError("Profile link must start with https://")
    return v or None



class CandidateCreate(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=40)
    location: str | None = Field(default=None, max_length=120)
    linkedin_url: str | None = Field(default=None, max_length=300)
    source: CandidateSource = CandidateSource.DIRECT
    summary: str | None = Field(default=None, max_length=10000)

    @field_validator("linkedin_url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        return _profile_url(v)


class CandidateUpdate(BaseModel):
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    location: str | None = Field(default=None, max_length=120)
    linkedin_url: str | None = Field(default=None, max_length=300)
    source: CandidateSource | None = None
    summary: str | None = Field(default=None, max_length=10000)

    @field_validator("linkedin_url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        return _profile_url(v)


class CandidateRead(ORMModel):
    id: uuid.UUID
    first_name: str
    last_name: str
    full_name: str
    email: str
    phone: str | None
    location: str | None
    linkedin_url: str | None
    source: CandidateSource
    summary: str | None
    created_at: datetime


class VacancyMini(ORMModel):
    id: uuid.UUID
    title: str
    status: VacancyStatus


class ApplicationBrief(ORMModel):
    id: uuid.UUID
    vacancy: VacancyMini
    stage: ApplicationStage
    stage_changed_at: datetime


class CandidateDetail(CandidateRead):
    applications: list[ApplicationBrief] = Field(default_factory=list)


# ---- Applications -----------------------------------------------------------------------


class ApplicationCreate(BaseModel):
    candidate_id: uuid.UUID | None = None
    candidate: CandidateCreate | None = Field(default=None, description="Create a new candidate")
    note: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def _one(self) -> "ApplicationCreate":
        if (self.candidate_id is None) == (self.candidate is None):
            raise ValueError("Give either candidate_id or candidate, not both")
        return self


class ApplicationRead(ORMModel):
    id: uuid.UUID
    vacancy: VacancyMini
    candidate: CandidateRead
    stage: ApplicationStage
    stage_changed_at: datetime
    rejection_reason: str | None
    employee_id: uuid.UUID | None
    created_at: datetime
    # Derived for the caller
    allowed_moves: list[ApplicationStage] = Field(default_factory=list)
    can_hire: bool = False


class StageMove(BaseModel):
    to_stage: ApplicationStage
    note: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def _no_direct_hire(self) -> "StageMove":
        if self.to_stage == ApplicationStage.HIRED:
            raise ValueError("Use the hire endpoint to record a hire")
        if self.to_stage == ApplicationStage.REJECTED and not (self.note and self.note.strip()):
            raise ValueError("A reason is required to reject a candidate")
        return self


class NoteCreate(BaseModel):
    note: str = Field(min_length=1, max_length=4000)


class ApplicationEventRead(ORMModel):
    id: uuid.UUID
    kind: str
    from_stage: str | None
    to_stage: str | None
    note: str | None
    recorded_by_label: str
    recorded_at: datetime


class HireRequest(BaseModel):
    employee_number: str = Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9\-_/]+$")
    work_email: EmailStr
    hire_date: date
    job_title: str | None = Field(default=None, min_length=1, max_length=160)
    note: str | None = Field(default=None, max_length=4000)


class RecruitmentSummary(BaseModel):
    pending_requisitions: int
    open_vacancies: int
    active_applications: int
    offers_out: int
    hires_this_year: int


# --- AI screening summaries (advisory) -----------------------------------------------------

class ScreeningRequirement(BaseModel):
    requirement: str
    evidence: Literal["shown", "partly_shown", "not_shown", "unclear"]
    detail: str


class ScreeningContent(BaseModel):
    overview: str
    requirements: list[ScreeningRequirement]
    relevant_experience: list[str]
    missing_information: list[str]
    questions_to_explore: list[str]


class ScreeningRead(BaseModel):
    id: uuid.UUID
    status: str
    content: ScreeningContent | None
    error: str | None
    model: str | None
    requested_by: str | None
    created_at: datetime
    finished_at: datetime | None
    out_of_date: bool


class ScreeningOverview(BaseModel):
    configured: bool
    enabled: bool
    can_generate: bool
    has_information: bool
    summaries: list[ScreeningRead]
