import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field

from app.models.enums import (
    ActionRisk,
    AgentActionStatus,
    AgentRunStatus,
    AgentStepKind,
    AgentStepStatus,
    AutonomyLevel,
)
from app.schemas.common import ORMModel


class AgentStatus(BaseModel):
    configured: bool
    enabled: bool
    can_use: bool
    level: AutonomyLevel
    model: str | None
    provider: str | None
    runs_today: int
    daily_run_limit: int


class AskInput(BaseModel):
    instruction: str = Field(min_length=1, max_length=4000)
    conversation_id: uuid.UUID | None = None


class ActionRead(ORMModel):
    id: uuid.UUID
    action: str
    risk: ActionRisk
    status: AgentActionStatus
    title: str
    details: dict[str, Any]
    result: dict[str, Any] | None
    error: str | None
    created_at: datetime
    decided_at: datetime | None
    href: str = "/"


class StepRead(ORMModel):
    seq: int
    kind: AgentStepKind
    agent: str
    name: str
    arguments: dict[str, Any]
    status: AgentStepStatus
    summary: str | None
    duration_ms: int


class Citation(BaseModel):
    ref: str
    cited: bool
    document_id: uuid.UUID
    title: str
    heading: str | None = None
    page: int | None = None
    text: str
    effective_from: date | None = None


class RunRead(ORMModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    instruction: str
    status: AgentRunStatus
    autonomy_level: AutonomyLevel
    answer: str | None
    error: str | None
    agents: list[str]
    model: str | None
    input_tokens: int
    output_tokens: int
    started_at: datetime
    finished_at: datetime | None
    steps: list[StepRead]
    actions: list[ActionRead]
    citations: list[Citation] = []


class ConversationRead(ORMModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationRead):
    runs: list[RunRead]


class OversightStep(ORMModel):
    kind: AgentStepKind
    agent: str
    name: str
    status: AgentStepStatus


class OversightAction(ORMModel):
    action: str
    risk: ActionRisk
    status: AgentActionStatus
    title: str


class OversightRun(BaseModel):
    """A run as seen by people overseeing the assistant: no question or answer text."""

    id: uuid.UUID
    user_name: str | None
    status: AgentRunStatus
    autonomy_level: AutonomyLevel
    agents: list[str]
    model: str | None
    input_tokens: int
    output_tokens: int
    started_at: datetime
    finished_at: datetime | None
    error: str | None
    steps: list[OversightStep]
    actions: list[OversightAction]


class PolicyRead(BaseModel):
    enabled: bool
    default_level: AutonomyLevel
    role_levels: dict[str, AutonomyLevel]
    daily_run_limit: int
    updated_at: datetime | None
    updated_by: str | None


class PolicyInput(BaseModel):
    enabled: bool
    default_level: AutonomyLevel
    role_levels: dict[str, AutonomyLevel] = Field(default_factory=dict)
    daily_run_limit: int = Field(ge=1, le=1000)


class Option(BaseModel):
    key: str
    label: str
    description: str | None = None


class ActionInfo(BaseModel):
    key: str
    label: str
    risk: ActionRisk
    permission: str


class AgentCatalogue(BaseModel):
    levels: list[Option]
    roles: list[Option]
    specialists: list[Option]
    actions: list[ActionInfo]


class AgentSummary(BaseModel):
    configured: bool
    enabled: bool
    runs_7d: int
    failed_7d: int
    people_7d: int
    actions_proposed_7d: int
    actions_executed_7d: int
    screenings_7d: int
    screenings_incomplete_7d: int
