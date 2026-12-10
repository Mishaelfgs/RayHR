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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, OrganisationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._types import str_enum
from app.models.enums import EmployeeEventType, EmploymentStatus, EmploymentType


class Department(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "departments"
    __table_args__ = (
        UniqueConstraint("organisation_id", "code", name="uq_departments_org_code"),
        UniqueConstraint("organisation_id", "name", name="uq_departments_org_name"),
    )

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("departments.id", ondelete="SET NULL")
    )
    head_employee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="SET NULL", use_alter=True)
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Position(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    """A budgeted role within a department (e.g. 'Senior Accountant', headcount 3)."""

    __tablename__ = "positions"
    __table_args__ = (
        UniqueConstraint("organisation_id", "code", name="uq_positions_org_code"),
        CheckConstraint("budgeted_headcount >= 0", name="budgeted_headcount_non_negative"),
    )

    title: Mapped[str] = mapped_column(String(160), nullable=False)
    code: Mapped[str] = mapped_column(String(30), nullable=False)
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("departments.id", ondelete="SET NULL"), index=True
    )
    grade: Mapped[str | None] = mapped_column(String(20))
    budgeted_headcount: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    department: Mapped[Department | None] = relationship(lazy="joined")


class Employee(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "employees"
    __table_args__ = (
        UniqueConstraint("organisation_id", "employee_number", name="uq_employees_org_number"),
        UniqueConstraint("organisation_id", "work_email", name="uq_employees_org_work_email"),
        CheckConstraint(
            "termination_date IS NULL OR termination_date >= hire_date",
            name="termination_after_hire",
        ),
        CheckConstraint("manager_id IS NULL OR manager_id <> id", name="not_own_manager"),
        Index("ix_employees_org_status", "organisation_id", "employment_status"),
        Index("ix_employees_org_department", "organisation_id", "department_id"),
        Index("ix_employees_org_last_name", "organisation_id", text("lower(last_name)")),
    )

    employee_number: Mapped[str] = mapped_column(String(30), nullable=False)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    preferred_name: Mapped[str | None] = mapped_column(String(100))
    work_email: Mapped[str] = mapped_column(String(320), nullable=False)
    job_title: Mapped[str] = mapped_column(String(160), nullable=False)
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("departments.id", ondelete="SET NULL")
    )
    position_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("positions.id", ondelete="SET NULL"), index=True
    )
    manager_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="SET NULL"), index=True
    )
    employment_status: Mapped[EmploymentStatus] = mapped_column(
        str_enum(EmploymentStatus, "employment_status"), nullable=False
    )
    employment_type: Mapped[EmploymentType] = mapped_column(
        str_enum(EmploymentType, "employment_type"), nullable=False
    )
    hire_date: Mapped[date] = mapped_column(Date, nullable=False)
    termination_date: Mapped[date | None] = mapped_column(Date)
    work_location: Mapped[str | None] = mapped_column(String(120))

    # Sensitive personal data: only returned to holders of `employees.read_sensitive`.
    personal_email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(40))
    date_of_birth: Mapped[date | None] = mapped_column(Date)

    department: Mapped[Department | None] = relationship(
        foreign_keys=[department_id], lazy="joined"
    )
    manager: Mapped["Employee | None"] = relationship(
        remote_side="Employee.id", foreign_keys=[manager_id], lazy="joined", join_depth=1
    )

    @property
    def full_name(self) -> str:
        return f"{self.preferred_name or self.first_name} {self.last_name}"


class EmployeeEvent(UUIDPrimaryKeyMixin, OrganisationScopedMixin, Base):
    """Employment history: one row per lifecycle or structural change to an employee."""

    __tablename__ = "employee_events"
    __table_args__ = (
        Index("ix_employee_events_employee_effective", "employee_id", "effective_date"),
    )

    employee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[EmployeeEventType] = mapped_column(
        str_enum(EmployeeEventType, "employee_event_type"), nullable=False
    )
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    changes: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    recorded_by_label: Mapped[str] = mapped_column(String(200), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EmergencyContact(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    """Sensitive personal data: readable/writable only with employees.read_sensitive."""

    __tablename__ = "emergency_contacts"

    employee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    relationship: Mapped[str] = mapped_column(String(80), nullable=False)
    phone: Mapped[str] = mapped_column(String(40), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320))
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
