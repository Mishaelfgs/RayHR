"""Learning: a course catalogue and each person's course assignments.

Completion dates and certificate expiry are plain date arithmetic. Nothing here grades
people or decides that someone has completed a course on their behalf: completion is
reported by the person or recorded by HR, and verified by a person where the course asks.
"""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, OrganisationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._types import str_enum
from app.models.enums import AssignmentSource, AssignmentStatus, CourseDelivery
from app.models.people import Employee

OPEN_STATUSES = ("assigned", "in_progress", "awaiting_verification")


class Course(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "courses"
    __table_args__ = (
        UniqueConstraint("organisation_id", "code", name="uq_courses_org_code"),
        CheckConstraint("duration_minutes IS NULL OR duration_minutes > 0",
                        name="duration_positive"),
        CheckConstraint("validity_months IS NULL OR validity_months BETWEEN 1 AND 120",
                        name="validity_range"),
        CheckConstraint("due_days BETWEEN 1 AND 365", name="due_days_range"),
    )

    code: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(60))
    delivery: Mapped[CourseDelivery] = mapped_column(
        str_enum(CourseDelivery, "course_delivery"), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(120))
    url: Mapped[str | None] = mapped_column(String(500))
    duration_minutes: Mapped[int | None] = mapped_column(Integer)
    validity_months: Mapped[int | None] = mapped_column(
        Integer, comment="Completion expires after this many months; NULL = never")
    verification_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    self_enrol: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    mandatory: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    mandatory_department_ids: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list,
        comment="Departments the course is mandatory for; empty = everyone")
    due_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=30, comment="Default days to complete once assigned")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))


class CourseAssignment(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    """One person taking one course once. Renewals are new assignments."""

    __tablename__ = "course_assignments"
    __table_args__ = (
        CheckConstraint("expires_on IS NULL OR completed_on IS NULL OR expires_on > completed_on",
                        name="expiry_after_completion"),
        CheckConstraint("status <> 'completed' OR completed_on IS NOT NULL",
                        name="completed_has_date"),
        Index("ix_course_assignments_org_status", "organisation_id", "status"),
        Index("ix_course_assignments_emp_course", "employee_id", "course_id"),
        Index("uq_course_assignments_one_open", "employee_id", "course_id", unique=True,
              postgresql_where=text(
                  "status IN ('assigned', 'in_progress', 'awaiting_verification')")),
    )

    employee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False)
    course_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("courses.id", ondelete="RESTRICT"), nullable=False,
        index=True)
    source: Mapped[AssignmentSource] = mapped_column(
        str_enum(AssignmentSource, "assignment_source"), nullable=False)
    assigned_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    status: Mapped[AssignmentStatus] = mapped_column(
        str_enum(AssignmentStatus, "assignment_status"), nullable=False,
        default=AssignmentStatus.ASSIGNED)
    due_date: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_on: Mapped[date | None] = mapped_column(Date)
    completion_note: Mapped[str | None] = mapped_column(Text)
    expires_on: Mapped[date | None] = mapped_column(Date)
    verified_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)
    cancelled_reason: Mapped[str | None] = mapped_column(Text)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    employee: Mapped[Employee] = relationship(lazy="joined")
    course: Mapped[Course] = relationship(lazy="joined")
