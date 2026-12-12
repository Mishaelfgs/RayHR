"""Stored AI workforce briefings.

A briefing keeps the exact figures it was written from (``facts``), so every point can be
traced back to the numbers and rule-based insights it cites, even after the data moves on.
``sections`` records which analytics sections fed it: a briefing is shown only to people
who can see every one of those sections. ``input_digest`` fingerprints the facts, so a
briefing is marked out of date once the same view's figures change.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, OrganisationScopedMixin, UUIDPrimaryKeyMixin
from app.models._types import str_enum
from app.models.enums import AgentRunStatus
from app.models.identity import User


class AnalyticsBriefing(UUIDPrimaryKeyMixin, OrganisationScopedMixin, Base):
    __tablename__ = "analytics_briefings"
    __table_args__ = (
        Index("ix_analytics_briefings_org_created", "organisation_id", "created_at"),
        Index("ix_analytics_briefings_user_created", "requested_by_user_id", "created_at"),
    )

    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    months: Mapped[int] = mapped_column(Integer, nullable=False)
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("departments.id", ondelete="SET NULL"))
    department_name: Mapped[str | None] = mapped_column(String(160))
    sections: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    facts: Mapped[dict] = mapped_column(JSONB, nullable=False)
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
