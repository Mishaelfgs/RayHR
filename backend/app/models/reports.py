"""Reports: runs and their files, and schedules the worker runs.

A run records who asked (or which schedule), the report and its parameters, and the
file it produced. The file lives in ``report_files`` so lists of runs never load it, and
it's deleted when the run expires. Runs are shared: anyone who could run the same report
can see and download them, because the report shows only data that permission already
opens to them.

A schedule runs with its owner's permissions, checked again at every run. Whoever last
changed a schedule becomes its owner.

A custom report is a saved way of reading one standard report: the columns to keep, rows
to filter, sorting and grouping (``spec``) and its default parameters. It never reaches
data its standard report doesn't, because it starts from that report's rows. It's private
to its owner or shared with everyone who can run the standard report.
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
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, OrganisationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._types import str_enum
from app.models.enums import ReportFormat, ReportFrequency, ReportRunStatus
from app.models.identity import User


class CustomReport(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "custom_reports"
    __table_args__ = (
        UniqueConstraint("organisation_id", "name", name="uq_custom_reports_org_name"),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    report_key: Mapped[str] = mapped_column(String(40), nullable=False,
                                            comment="The standard report it reads")
    spec: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict,
                                       comment="Columns, filters, sorting and grouping")
    params: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    shared: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True)

    owner: Mapped[User | None] = relationship(lazy="joined")


class ReportSchedule(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "report_schedules"
    __table_args__ = (
        UniqueConstraint("organisation_id", "name", name="uq_report_schedules_org_name"),
        CheckConstraint("hour BETWEEN 0 AND 23", name="hour_range"),
        CheckConstraint("(frequency = 'weekly') = (weekday IS NOT NULL)", name="weekly_has_day"),
        CheckConstraint("weekday IS NULL OR weekday BETWEEN 0 AND 6", name="weekday_range"),
        CheckConstraint("(frequency = 'monthly') = (day_of_month IS NOT NULL)",
                        name="monthly_has_day"),
        CheckConstraint("day_of_month IS NULL OR day_of_month BETWEEN 1 AND 28",
                        name="day_of_month_range"),
        Index("ix_report_schedules_due", "next_run_at", postgresql_where="is_active"),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    report_key: Mapped[str] = mapped_column(String(40), nullable=False)
    params: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    format: Mapped[ReportFormat] = mapped_column(str_enum(ReportFormat, "report_format"),
                                                 nullable=False)
    frequency: Mapped[ReportFrequency] = mapped_column(
        str_enum(ReportFrequency, "report_frequency"), nullable=False)
    weekday: Mapped[int | None] = mapped_column(Integer, comment="0 is Monday")
    day_of_month: Mapped[int | None] = mapped_column(Integer)
    hour: Mapped[int] = mapped_column(Integer, nullable=False,
                                      comment="Local hour in the organisation's time zone")
    recipient_user_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    paused_reason: Mapped[str | None] = mapped_column(Text)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("report_runs.id", ondelete="SET NULL",
                                       use_alter=True, name="fk_report_schedules_last_run"))
    custom_report_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("custom_reports.id"), index=True,
        comment="A custom report can't be deleted while a schedule runs it")

    owner: Mapped[User | None] = relationship(lazy="joined")
    custom_report: Mapped[CustomReport | None] = relationship(lazy="joined")


class ReportRun(UUIDPrimaryKeyMixin, OrganisationScopedMixin, Base):
    __tablename__ = "report_runs"
    __table_args__ = (
        UniqueConstraint("schedule_id", "scheduled_for", name="uq_report_runs_schedule_slot"),
        Index("ix_report_runs_org_created", "organisation_id", "created_at"),
        Index("ix_report_runs_expiry", "expires_at",
              postgresql_where="status = 'succeeded'"),
    )

    report_key: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    params: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    period_start: Mapped[date | None] = mapped_column(Date)
    period_end: Mapped[date | None] = mapped_column(Date)
    format: Mapped[ReportFormat] = mapped_column(str_enum(ReportFormat, "report_run_format"),
                                                 nullable=False)
    status: Mapped[ReportRunStatus] = mapped_column(
        str_enum(ReportRunStatus, "report_run_status"), nullable=False)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("report_schedules.id", ondelete="SET NULL"), index=True)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    filename: Mapped[str | None] = mapped_column(String(200))
    content_type: Mapped[str | None] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha256: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
    delivered_to: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list,
        comment="Labels of the people a scheduled run was sent to")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                 server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    custom_report_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("custom_reports.id", ondelete="SET NULL"), index=True)

    requested_by: Mapped[User | None] = relationship(lazy="joined")
    custom_report: Mapped[CustomReport | None] = relationship(lazy="joined")
    schedule: Mapped[ReportSchedule | None] = relationship(
        lazy="joined", foreign_keys=[schedule_id])


class ReportFile(OrganisationScopedMixin, Base):
    """A run's file. Deleted when the run expires."""

    __tablename__ = "report_files"

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("report_runs.id", ondelete="CASCADE"), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
