"""AI assistant: per-organisation policy, conversations, runs, steps and proposed actions.

The assistant (OpenAI Agents SDK) acts only through RayHR's own tools, as the person who
asked and with their permissions. Every tool call and handoff is recorded as a step.
Anything that changes a record is an action: a proposal the person confirms, or, at the
controlled-autonomy level, a low-risk change made at once. Both run through the same
services and audit trail as the rest of RayHR.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, OrganisationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._types import str_enum
from app.models.enums import (
    ActionRisk,
    AgentActionStatus,
    AgentRunStatus,
    AgentStepKind,
    AgentStepStatus,
    AutonomyLevel,
)
from app.models.identity import User


class AgentPolicy(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    """One per organisation. Without a row the defaults in ``services.agents`` apply."""

    __tablename__ = "agent_policies"
    __table_args__ = (
        UniqueConstraint("organisation_id", name="uq_agent_policies_org"),
        CheckConstraint("daily_run_limit BETWEEN 1 AND 1000", name="daily_run_limit_range"),
    )

    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    default_level: Mapped[AutonomyLevel] = mapped_column(
        str_enum(AutonomyLevel, "autonomy_level"), nullable=False,
        default=AutonomyLevel.EXECUTE_WITH_APPROVAL)
    # {role key: level}. A person gets the highest level among their roles; a role that
    # isn't listed uses the default.
    role_levels: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict,
                                              server_default=text("'{}'::jsonb"))
    daily_run_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))

    updated_by: Mapped[User | None] = relationship(lazy="joined")


class AgentConversation(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    """A thread with the assistant. Only the person who started it can read it."""

    __tablename__ = "agent_conversations"
    __table_args__ = (Index("ix_agent_conversations_user", "user_id", "updated_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # The agent that answered last, so a follow-up continues with the same specialist.
    last_agent: Mapped[str | None] = mapped_column(String(40))
    # Model input items carried into the next turn (bounded).
    items: Mapped[list] = mapped_column(JSONB, nullable=False, default=list,
                                        server_default=text("'[]'::jsonb"))


class AgentRun(UUIDPrimaryKeyMixin, OrganisationScopedMixin, Base):
    """One instruction and its answer."""

    __tablename__ = "agent_runs"
    __table_args__ = (
        Index("ix_agent_runs_org_started", "organisation_id", "started_at"),
        Index("ix_agent_runs_user_started", "user_id", "started_at"),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_conversations.id", ondelete="CASCADE"),
        nullable=False, index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    instruction: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[AgentRunStatus] = mapped_column(
        str_enum(AgentRunStatus, "agent_run_status"), nullable=False,
        default=AgentRunStatus.RUNNING)
    autonomy_level: Mapped[AutonomyLevel] = mapped_column(
        str_enum(AutonomyLevel, "autonomy_level"), nullable=False)
    answer: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    agents: Mapped[list] = mapped_column(JSONB, nullable=False, default=list,
                                         server_default=text("'[]'::jsonb"))
    model: Mapped[str | None] = mapped_column(String(80))
    # Policy passages the answer cites ([P1], ...): document, place and a short quote.
    citations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list,
                                            server_default=text("'[]'::jsonb"))
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                 server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User | None] = relationship(lazy="joined")
    steps: Mapped[list["AgentStep"]] = relationship(
        back_populates="run", order_by="AgentStep.seq", lazy="selectin")
    actions: Mapped[list["AgentAction"]] = relationship(
        back_populates="run", order_by="AgentAction.created_at", lazy="selectin")


class AgentStep(UUIDPrimaryKeyMixin, OrganisationScopedMixin, Base):
    __tablename__ = "agent_steps"
    __table_args__ = (UniqueConstraint("run_id", "seq", name="uq_agent_steps_run_seq"),)

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False,
        index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[AgentStepKind] = mapped_column(str_enum(AgentStepKind, "agent_step_kind"),
                                                nullable=False)
    agent: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    arguments: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict,
                                            server_default=text("'{}'::jsonb"))
    status: Mapped[AgentStepStatus] = mapped_column(
        str_enum(AgentStepStatus, "agent_step_status"), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                 server_default=func.now())

    run: Mapped[AgentRun] = relationship(back_populates="steps")


class AgentAction(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    """A change the assistant prepared. It runs as the person, through RayHR's services."""

    __tablename__ = "agent_actions"
    __table_args__ = (Index("ix_agent_actions_user_status", "user_id", "status"),)

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False,
        index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    risk: Mapped[ActionRisk] = mapped_column(str_enum(ActionRisk, "action_risk"), nullable=False)
    status: Mapped[AgentActionStatus] = mapped_column(
        str_enum(AgentActionStatus, "agent_action_status"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # What the person sees before confirming (computed by RayHR, not by the model).
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict,
                                          server_default=text("'{}'::jsonb"))
    params: Mapped[dict] = mapped_column(JSONB, nullable=False)
    result: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    error: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    run: Mapped[AgentRun] = relationship(back_populates="actions")


class ScreeningSummary(UUIDPrimaryKeyMixin, OrganisationScopedMixin, Base):
    """An AI-written summary of how an application's information lines up with a vacancy.

    Advisory only: it has no score, ranking or recommendation, and nothing reads it to move
    an application. The candidate's name and contact details are never sent to the model.
    ``input_digest`` fingerprints what was sent, so a summary is shown as out of date once
    the vacancy or the candidate's information changes.
    """

    __tablename__ = "screening_summaries"
    __table_args__ = (
        Index("ix_screening_summaries_application", "application_id", "created_at"),
        Index("ix_screening_summaries_user_created", "requested_by_user_id", "created_at"),
    )

    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    status: Mapped[AgentRunStatus] = mapped_column(
        str_enum(AgentRunStatus, "agent_run_status"), nullable=False,
        default=AgentRunStatus.RUNNING)
    content: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    input_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str | None] = mapped_column(String(80))
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                 server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    requested_by: Mapped[User | None] = relationship(lazy="joined")
