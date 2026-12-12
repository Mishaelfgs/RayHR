"""Workforce analytics responses. Every number is computed by a query or by plain
arithmetic on query results; none comes from a model."""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

Section = Literal["workforce", "recruitment", "leave", "performance", "learning"]
Severity = Literal["info", "watch", "concern"]


class PeriodRead(BaseModel):
    months: int
    start: date
    end: date
    previous_start: date
    previous_end: date


class DepartmentRef(BaseModel):
    id: uuid.UUID
    name: str


# --- Workforce ---------------------------------------------------------------------------

class WorkforceSummary(BaseModel):
    headcount: int
    headcount_at_start: int
    net_change: int
    hires: int
    exits: int
    first_year_exits: int
    average_headcount: float
    # Exits as a share of average headcount, in per cent. None when the group is too small.
    turnover_rate: float | None
    annualised_turnover_rate: float | None
    previous_hires: int
    previous_exits: int
    previous_turnover_rate: float | None


class TrendPoint(BaseModel):
    month: str  # YYYY-MM
    headcount: int
    hires: int
    exits: int


class DepartmentWorkforce(BaseModel):
    department_id: uuid.UUID | None
    department: str
    headcount: int
    hires: int
    exits: int
    average_headcount: float
    turnover_rate: float | None
    suppressed: bool


class CountSlice(BaseModel):
    label: str
    count: int


class Workforce(BaseModel):
    summary: WorkforceSummary
    trend: list[TrendPoint]
    departments: list[DepartmentWorkforce]
    # Distributions are withheld (None) for groups of fewer than MIN_GROUP people.
    tenure: list[CountSlice] | None
    employment_types: list[CountSlice] | None


# --- Recruitment -------------------------------------------------------------------------

class FunnelStage(BaseModel):
    stage: str
    reached: int
    # Share of the previous stage that reached this one, in per cent.
    conversion: float | None


class SourceRow(BaseModel):
    source: str
    applications: int
    hires: int


class OpenVacancy(BaseModel):
    id: uuid.UUID
    title: str
    department: str | None
    days_open: int
    applications: int


class Recruitment(BaseModel):
    applications: int
    hires: int
    rejected: int
    withdrawn: int
    in_progress: int
    funnel: list[FunnelStage]
    sources: list[SourceRow]
    median_days_to_hire: float | None
    hires_timed: int
    previous_median_days_to_hire: float | None
    previous_hires_timed: int
    open_vacancies: int
    vacancies_open_over_60_days: int
    oldest_vacancies: list[OpenVacancy]


# --- Leave -------------------------------------------------------------------------------

class LeaveMonth(BaseModel):
    month: str
    leave_type: str
    days: float


class LeaveTypeTotal(BaseModel):
    leave_type: str
    colour: str | None
    days: float
    requests: int


class DepartmentLeave(BaseModel):
    department_id: uuid.UUID | None
    department: str
    days: float | None
    days_per_employee: float | None
    suppressed: bool


class Leave(BaseModel):
    days: float
    requests: int
    days_per_employee: float | None
    previous_days: float
    previous_days_per_employee: float | None
    pending_requests: int
    upcoming_days: float
    upcoming_requests: int
    # Breakdowns by type are withheld for groups of fewer than MIN_GROUP people.
    suppressed: bool
    by_type: list[LeaveTypeTotal] | None
    by_month: list[LeaveMonth] | None
    departments: list[DepartmentLeave]


# --- Performance -------------------------------------------------------------------------

class RatingCount(BaseModel):
    rating: int
    count: int


class CycleProgress(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    ends_on: date
    manager_review_due: date | None
    reviews: int
    completed: int
    completion_rate: float | None


class Performance(BaseModel):
    ratings_recorded: int
    # Withheld when fewer than MIN_GROUP ratings were recorded.
    rating_distribution: list[RatingCount] | None
    average_rating: float | None
    cycles: list[CycleProgress]
    goals_due: int
    goals_by_status: list[CountSlice]
    overdue_goals: int


# --- Learning ----------------------------------------------------------------------------

class DepartmentCompliance(BaseModel):
    department_id: uuid.UUID | None
    department: str
    required: int
    compliant: int
    compliance_rate: float | None
    suppressed: bool


class CompletionMonth(BaseModel):
    month: str
    completions: int


class Learning(BaseModel):
    mandatory_required: int
    mandatory_compliant: int
    compliance_rate: float | None
    departments: list[DepartmentCompliance]
    overdue: int
    expiring_soon: int
    completions: int
    completions_by_month: list[CompletionMonth]


# --- Insights ----------------------------------------------------------------------------

class Evidence(BaseModel):
    label: str
    value: float | int | str
    unit: str | None = None


class Insight(BaseModel):
    ref: str  # I1, I2, ...
    section: Section
    severity: Severity
    title: str
    detail: str
    evidence: list[Evidence]
    basis: str  # how the figures were worked out


class Analytics(BaseModel):
    as_of: date
    period: PeriodRead
    department: DepartmentRef | None
    min_group: int
    sections: list[Section]
    workforce: Workforce
    recruitment: Recruitment | None
    leave: Leave | None
    performance: Performance | None
    learning: Learning | None
    insights: list[Insight]


# --- Briefings ---------------------------------------------------------------------------

class BriefingInput(BaseModel):
    months: int = 12
    department_id: uuid.UUID | None = None


class BriefingPoint(BaseModel):
    text: str
    refs: list[str]


class BriefingContent(BaseModel):
    summary: str
    points: list[BriefingPoint]
    questions: list[str]


class BriefingSource(BaseModel):
    ref: str
    kind: Literal["metric", "insight"]
    section: Section
    title: str
    detail: str


class BriefingRead(BaseModel):
    id: uuid.UUID
    status: str
    months: int
    department_id: uuid.UUID | None
    department: str | None
    sections: list[Section]
    content: BriefingContent | None
    sources: list[BriefingSource]
    error: str | None
    model: str | None
    requested_by: str | None
    created_at: datetime
    finished_at: datetime | None
    # The figures have moved on since it was written (same view only).
    out_of_date: bool


class BriefingOverview(BaseModel):
    configured: bool
    enabled: bool
    can_generate: bool
    reason: str | None
    briefings: list[BriefingRead]
