"""Attendance: time records (clock in/out) and correction requests.

Worked time is plain arithmetic on stored timestamps: (clock_out - clock_in) - breaks.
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
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, OrganisationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._types import str_enum
from app.models.enums import AttendanceSource, CorrectionStatus
from app.models.people import Employee


class AttendanceRecord(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "attendance_records"
    __table_args__ = (
        CheckConstraint("clock_out IS NULL OR clock_out > clock_in", name="out_after_in"),
        CheckConstraint("break_minutes >= 0", name="break_non_negative"),
        Index("ix_attendance_records_emp_date", "employee_id", "work_date"),
        Index("ix_attendance_records_org_date", "organisation_id", "work_date"),
        # Someone can only be clocked in once at a time.
        Index("uq_attendance_records_one_open", "employee_id", unique=True,
              postgresql_where=text("clock_out IS NULL")),
    )

    employee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False)
    work_date: Mapped[date] = mapped_column(Date, nullable=False,
                                            comment="Local date of clock_in in the org timezone")
    clock_in: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    clock_out: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    break_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source: Mapped[AttendanceSource] = mapped_column(
        str_enum(AttendanceSource, "attendance_source"), nullable=False,
        default=AttendanceSource.CLOCK)
    note: Mapped[str | None] = mapped_column(Text)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))

    employee: Mapped[Employee] = relationship(lazy="joined")

    @property
    def worked_minutes(self) -> int | None:
        if self.clock_out is None:
            return None
        return max(0, int((self.clock_out - self.clock_in).total_seconds() // 60)
                   - self.break_minutes)


class AttendanceCorrection(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    """A request to fix or add a time record, decided through the Approval Centre."""

    __tablename__ = "attendance_corrections"
    __table_args__ = (
        CheckConstraint("clock_out > clock_in", name="out_after_in"),
        CheckConstraint("break_minutes >= 0", name="break_non_negative"),
        Index("ix_attendance_corrections_org_status", "organisation_id", "status"),
    )

    employee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False,
        index=True)
    record_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("attendance_records.id", ondelete="SET NULL"))
    work_date: Mapped[date] = mapped_column(Date, nullable=False)
    clock_in: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    clock_out: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    break_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[CorrectionStatus] = mapped_column(
        str_enum(CorrectionStatus, "correction_status"), nullable=False,
        default=CorrectionStatus.PENDING)
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("approvals.id", ondelete="SET NULL"))
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    decision_note: Mapped[str | None] = mapped_column(Text)
    previous: Mapped[dict | None] = mapped_column(
        JSONB, comment="The record as it was before an approved correction replaced it")
    record_label: Mapped[str | None] = mapped_column(String(80))

    employee: Mapped[Employee] = relationship(lazy="joined")
