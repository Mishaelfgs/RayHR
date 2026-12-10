import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, OrganisationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._types import str_enum
from app.models.enums import ActorType, ApprovalStatus, RiskLevel
from app.models.identity import User


class Approval(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    """A human approval gate. Workflows and (later) agents create these; people decide them."""

    __tablename__ = "approvals"
    __table_args__ = (Index("ix_approvals_org_status_created", "organisation_id", "status",
                            "created_at"),)

    approval_type: Mapped[str] = mapped_column(String(60), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ApprovalStatus] = mapped_column(
        str_enum(ApprovalStatus, "approval_status"), nullable=False,
        default=ApprovalStatus.PENDING,
    )
    risk_level: Mapped[RiskLevel] = mapped_column(
        str_enum(RiskLevel, "risk_level"), nullable=False, default=RiskLevel.LOW
    )
    # Permission an approver must hold to decide this request.
    required_permission: Mapped[str] = mapped_column(
        String(80), nullable=False, default="approvals.decide"
    )
    requested_by_type: Mapped[ActorType] = mapped_column(
        str_enum(ActorType, "approval_requester_type"), nullable=False, default=ActorType.USER
    )
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # When set, only this user (or a holder of approvals.decide_sensitive, as escalation)
    # may decide. Used to route e.g. leave requests to the employee's line manager.
    assignee_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    subject_type: Mapped[str | None] = mapped_column(String(60))
    subject_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)

    requested_by: Mapped[User | None] = relationship(
        foreign_keys=[requested_by_user_id], lazy="joined"
    )
    decided_by: Mapped[User | None] = relationship(
        foreign_keys=[decided_by_user_id], lazy="joined"
    )
    assignee: Mapped[User | None] = relationship(foreign_keys=[assignee_user_id], lazy="joined")


class AuditEvent(UUIDPrimaryKeyMixin, Base):
    """Append-only audit trail. UPDATE/DELETE are rejected by a database trigger.

    Actor identity is snapshotted (id + label) rather than foreign-keyed so that the
    record never needs to change when users are modified or removed.
    """

    __tablename__ = "audit_events"
    __tenant_scoped__ = True
    __table_args__ = (Index("ix_audit_events_org_occurred", "organisation_id", "occurred_at"),
                      Index("ix_audit_events_entity", "entity_type", "entity_id"))

    organisation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organisations.id", ondelete="RESTRICT"), nullable=False
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    actor_type: Mapped[ActorType] = mapped_column(
        str_enum(ActorType, "audit_actor_type"), nullable=False
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    actor_label: Mapped[str] = mapped_column(String(200), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    entity_type: Mapped[str | None] = mapped_column(String(60))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    request_id: Mapped[str | None] = mapped_column(String(64))
