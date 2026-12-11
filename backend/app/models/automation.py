"""Automation: workflow definitions, the event outbox, runs and step runs.

A workflow is a short list of whitelisted steps (notify, request approval, wait,
condition). Runs execute a snapshot of the definition taken when they start, so editing a
workflow never changes a run that is already in flight. Workflows can't decide approvals
or change HR records: anything with an effect goes through a human approval.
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
    JobRunStatus,
    WorkflowRunStatus,
    WorkflowStepStatus,
    WorkflowTrigger,
)
from app.models.identity import User


class Workflow(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "workflows"
    __table_args__ = (
        UniqueConstraint("organisation_id", "name", name="uq_workflows_org_name"),
        CheckConstraint("max_attempts BETWEEN 1 AND 5", name="max_attempts_range"),
        CheckConstraint("(trigger_type = 'event') = (trigger_event IS NOT NULL)",
                        name="event_trigger_has_event"),
        CheckConstraint("(trigger_type = 'schedule') = (schedule IS NOT NULL)",
                        name="schedule_trigger_has_schedule"),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    trigger_type: Mapped[WorkflowTrigger] = mapped_column(
        str_enum(WorkflowTrigger, "workflow_trigger"), nullable=False)
    trigger_event: Mapped[str | None] = mapped_column(String(60))
    schedule: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    conditions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list,
                                             server_default=text("'[]'::jsonb"))
    steps: Mapped[list] = mapped_column(JSONB, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))

    created_by: Mapped[User | None] = relationship(foreign_keys=[created_by_user_id],
                                                   lazy="joined")
    updated_by: Mapped[User | None] = relationship(foreign_keys=[updated_by_user_id],
                                                   lazy="joined")


class WorkflowEvent(UUIDPrimaryKeyMixin, OrganisationScopedMixin, Base):
    """Transactional outbox: domain services write these in the same transaction as the
    change they describe; the worker turns them into runs."""

    __tablename__ = "workflow_events"
    __table_args__ = (
        Index("ix_workflow_events_unprocessed", "occurred_at",
              postgresql_where=text("processed_at IS NULL")),
    )

    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    subject_type: Mapped[str | None] = mapped_column(String(60))
    subject_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    context: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    actor_label: Mapped[str] = mapped_column(String(200), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    runs_started: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class WorkflowRun(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "workflow_runs"
    __table_args__ = (
        # One run per workflow per event, and per scheduled slot: re-delivery is harmless.
        UniqueConstraint("workflow_id", "idempotency_key", name="uq_workflow_runs_idempotency"),
        Index("ix_workflow_runs_due", "next_attempt_at",
              postgresql_where=text("status IN ('queued', 'waiting', 'running')")),
        Index("ix_workflow_runs_org_created", "organisation_id", "created_at"),
    )

    workflow_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False,
        index=True)
    workflow_version: Mapped[int] = mapped_column(Integer, nullable=False)
    definition: Mapped[dict] = mapped_column(JSONB, nullable=False,
                                             comment="Snapshot of steps and settings at start")
    trigger: Mapped[WorkflowTrigger] = mapped_column(
        str_enum(WorkflowTrigger, "workflow_run_trigger"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workflow_events.id", ondelete="SET NULL"))
    context: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[WorkflowRunStatus] = mapped_column(
        str_enum(WorkflowRunStatus, "workflow_run_status"), nullable=False,
        default=WorkflowRunStatus.QUEUED)
    current_step: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0,
                                          comment="Failed attempts of the current step")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    waiting_approval_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("approvals.id", ondelete="SET NULL"))
    last_error: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str | None] = mapped_column(String(300))
    started_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    workflow: Mapped[Workflow] = relationship(lazy="joined")
    started_by: Mapped[User | None] = relationship(lazy="joined")


class WorkflowStepRun(UUIDPrimaryKeyMixin, OrganisationScopedMixin, Base):
    __tablename__ = "workflow_step_runs"
    __table_args__ = (Index("ix_workflow_step_runs_run", "run_id", "started_at"),)

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workflow_runs.id", ondelete="CASCADE"), nullable=False)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    step_type: Mapped[str] = mapped_column(String(40), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[WorkflowStepStatus] = mapped_column(
        str_enum(WorkflowStepStatus, "workflow_step_status"), nullable=False)
    summary: Mapped[str] = mapped_column(String(500), nullable=False)
    output: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ScheduledJobRun(UUIDPrimaryKeyMixin, OrganisationScopedMixin, Base):
    """One run of a built-in scheduled HR job for one organisation and period (e.g. a day
    or a year). The unique key makes each period run at most once, whichever worker
    claims it."""

    __tablename__ = "scheduled_job_runs"
    __table_args__ = (
        UniqueConstraint("organisation_id", "job_key", "period", name="uq_job_runs_period"),
        Index("ix_job_runs_org_started", "organisation_id", "started_at"),
    )

    job_key: Mapped[str] = mapped_column(String(40), nullable=False)
    period: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[JobRunStatus] = mapped_column(
        str_enum(JobRunStatus, "job_run_status"), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict,
                                          server_default=text("'{}'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text)


class WorkerHeartbeat(Base):
    """One row per automation worker process, updated after every pass, so monitoring can
    tell a stalled or stopped worker from an idle one. Holds no organisation data."""

    __tablename__ = "worker_heartbeats"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    hostname: Mapped[str] = mapped_column(String(255), nullable=False)
    pid: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_pass_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    passes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_passes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_result: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict,
                                              comment="Counts from the last pass")
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
