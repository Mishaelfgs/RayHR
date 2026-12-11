import uuid
from datetime import date

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, OrganisationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._types import str_enum
from app.models.enums import LeaveAccrual, LeaveAdjustmentKind, LeaveRequestStatus
from app.models.people import Employee


class LeaveType(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "leave_types"
    __table_args__ = (
        UniqueConstraint("organisation_id", "code", name="uq_leave_types_org_code"),
        CheckConstraint("annual_entitlement_days >= 0", name="entitlement_non_negative"),
        CheckConstraint("carry_over_max_days >= 0", name="carry_over_non_negative"),
        CheckConstraint("carry_over_expiry_month BETWEEN 1 AND 12",
                        name="carry_over_expiry_month_valid"),
    )

    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    # Days granted per calendar year (pro-rated for joiners/leavers). 0 = unlimited/untracked.
    annual_entitlement_days: Mapped[float] = mapped_column(Numeric(5, 1), nullable=False)
    tracks_balance: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_paid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    colour: Mapped[str | None] = mapped_column(String(20))
    accrual: Mapped[LeaveAccrual] = mapped_column(
        str_enum(LeaveAccrual, "leave_accrual"), nullable=False, default=LeaveAccrual.UPFRONT,
        server_default=LeaveAccrual.UPFRONT.value)
    # Unused days moved into the next year on 1 January (0: none).
    carry_over_max_days: Mapped[float] = mapped_column(
        Numeric(5, 1), nullable=False, default=0, server_default=text("0"))
    # Carried days not used by the end of this month of the new year expire (None: never).
    carry_over_expiry_month: Mapped[int | None] = mapped_column(Integer)


class PublicHoliday(UUIDPrimaryKeyMixin, OrganisationScopedMixin, Base):
    __tablename__ = "public_holidays"
    __table_args__ = (UniqueConstraint("organisation_id", "holiday_date",
                                       name="uq_public_holidays_org_date"),)

    holiday_date: Mapped[date] = mapped_column(Date, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)


class LeaveRequest(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "leave_requests"
    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="end_after_start"),
        CheckConstraint("days > 0", name="days_positive"),
        CheckConstraint("NOT half_day OR start_date = end_date", name="half_day_single_date"),
        Index("ix_leave_requests_employee_dates", "employee_id", "start_date", "end_date"),
        Index("ix_leave_requests_org_status", "organisation_id", "status"),
    )

    employee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False
    )
    leave_type_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leave_types.id", ondelete="RESTRICT"), nullable=False
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    half_day: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Working days, computed by the backend at submission (weekends + holidays excluded).
    days: Mapped[float] = mapped_column(Numeric(5, 1), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[LeaveRequestStatus] = mapped_column(
        str_enum(LeaveRequestStatus, "leave_request_status"), nullable=False,
        default=LeaveRequestStatus.PENDING,
    )
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("approvals.id", ondelete="SET NULL")
    )
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    decision_note: Mapped[str | None] = mapped_column(Text)

    employee: Mapped[Employee] = relationship(lazy="joined")
    leave_type: Mapped[LeaveType] = relationship(lazy="joined")


class LeaveAdjustment(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    """Manual credit (+) or debit (-) to a balance, e.g. carry-over. Always audited."""

    __tablename__ = "leave_adjustments"
    __table_args__ = (
        CheckConstraint("days <> 0", name="days_non_zero"),
        Index("ix_leave_adjustments_employee_year", "employee_id", "year"),
        # Scheduled jobs write each automatic adjustment at most once.
        Index("uq_leave_adjustments_automatic", "employee_id", "leave_type_id", "year", "kind",
              unique=True, postgresql_where=text("kind <> 'manual'")),
    )

    employee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False
    )
    leave_type_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leave_types.id", ondelete="RESTRICT"), nullable=False
    )
    year: Mapped[int] = mapped_column(nullable=False)
    days: Mapped[float] = mapped_column(Numeric(5, 1), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_by_label: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[LeaveAdjustmentKind] = mapped_column(
        str_enum(LeaveAdjustmentKind, "leave_adjustment_kind"), nullable=False,
        default=LeaveAdjustmentKind.MANUAL, server_default=LeaveAdjustmentKind.MANUAL.value)
