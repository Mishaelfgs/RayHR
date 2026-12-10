"""Performance: review cycles, goals with check-ins, and reviews.

Ratings are whole numbers on a fixed 1-5 scale, given by a person. Nothing here derives a
rating from goal progress or any other data.
"""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, OrganisationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._types import str_enum
from app.models.enums import CycleStatus, GoalStatus, ReviewStatus
from app.models.people import Employee


class PerformanceCycle(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "performance_cycles"
    __table_args__ = (
        CheckConstraint("ends_on >= starts_on", name="period_order"),
        UniqueConstraint("organisation_id", "name", name="uq_performance_cycles_org_name"),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    self_review_due: Mapped[date | None] = mapped_column(Date)
    manager_review_due: Mapped[date | None] = mapped_column(Date)
    status: Mapped[CycleStatus] = mapped_column(
        str_enum(CycleStatus, "cycle_status"), nullable=False, default=CycleStatus.DRAFT)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Goal(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "goals"
    __table_args__ = (
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress_range"),
        Index("ix_goals_org_employee", "organisation_id", "employee_id"),
    )

    employee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False)
    cycle_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("performance_cycles.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[GoalStatus] = mapped_column(
        str_enum(GoalStatus, "goal_status"), nullable=False, default=GoalStatus.NOT_STARTED)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))

    employee: Mapped[Employee] = relationship(lazy="joined")
    cycle: Mapped[PerformanceCycle | None] = relationship(lazy="joined")


class GoalCheckIn(UUIDPrimaryKeyMixin, OrganisationScopedMixin, Base):
    """Append-only progress history for a goal."""

    __tablename__ = "goal_check_ins"
    __table_args__ = (
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress_range"),
        Index("ix_goal_check_ins_goal", "goal_id", "recorded_at"),
    )

    goal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("goals.id", ondelete="CASCADE"), nullable=False)
    progress: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[GoalStatus] = mapped_column(str_enum(GoalStatus, "check_in_goal_status"),
                                               nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    recorded_by_label: Mapped[str] = mapped_column(String(200), nullable=False)
    recorded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                  server_default=func.now())


class PerformanceReview(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    """One employee's review in one cycle.

    ``reviewer_id`` is the line manager when the cycle was activated (or when HR
    reassigned it), so a later reorganisation doesn't move a half-written review.
    """

    __tablename__ = "performance_reviews"
    __table_args__ = (
        UniqueConstraint("cycle_id", "employee_id", name="uq_performance_reviews_cycle_employee"),
        CheckConstraint("self_rating IS NULL OR self_rating BETWEEN 1 AND 5",
                        name="self_rating_range"),
        CheckConstraint("rating IS NULL OR rating BETWEEN 1 AND 5", name="rating_range"),
        Index("ix_performance_reviews_org_cycle_status", "organisation_id", "cycle_id", "status"),
    )

    cycle_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("performance_cycles.id", ondelete="CASCADE"),
        nullable=False)
    employee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False,
        index=True)
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="SET NULL"), index=True)
    status: Mapped[ReviewStatus] = mapped_column(
        str_enum(ReviewStatus, "review_status"), nullable=False,
        default=ReviewStatus.SELF_ASSESSMENT)
    self_assessment: Mapped[str | None] = mapped_column(Text)
    self_rating: Mapped[int | None] = mapped_column(Integer)
    self_submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    manager_assessment: Mapped[str | None] = mapped_column(Text)
    rating: Mapped[int | None] = mapped_column(Integer)
    manager_submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    employee_comment: Mapped[str | None] = mapped_column(Text)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    cycle: Mapped[PerformanceCycle] = relationship(lazy="joined")
    employee: Mapped[Employee] = relationship(foreign_keys=[employee_id], lazy="joined")
    reviewer: Mapped[Employee | None] = relationship(foreign_keys=[reviewer_id], lazy="joined")


class ReviewEvent(UUIDPrimaryKeyMixin, OrganisationScopedMixin, Base):
    """Append-only history of a review: submissions, acknowledgement, HR interventions."""

    __tablename__ = "review_events"
    __table_args__ = (Index("ix_review_events_review", "review_id", "recorded_at"),)

    review_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("performance_reviews.id", ondelete="CASCADE"),
        nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(32))
    to_status: Mapped[str | None] = mapped_column(String(32))
    note: Mapped[str | None] = mapped_column(Text)
    recorded_by_label: Mapped[str] = mapped_column(String(200), nullable=False)
    recorded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                  server_default=func.now())
