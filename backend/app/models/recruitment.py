"""Recruitment: requisition -> approval -> vacancy -> candidate applications.

Only facts needed to run a fair, auditable process are stored about candidates.
No protected characteristics (age, ethnicity, religion, health, ...) are collected.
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
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, OrganisationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._types import str_enum
from app.models.enums import (
    ApplicationStage,
    CandidateSource,
    EmploymentType,
    RequisitionStatus,
    VacancyStatus,
)
from app.models.identity import User
from app.models.people import Department, Employee, Position


class JobRequisition(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    """A request to hire, which must be approved before a vacancy can be opened."""

    __tablename__ = "job_requisitions"
    __table_args__ = (
        CheckConstraint("headcount BETWEEN 1 AND 500", name="headcount_range"),
        CheckConstraint("salary_min IS NULL OR salary_max IS NULL OR salary_max >= salary_min",
                        name="salary_range"),
        Index("ix_job_requisitions_org_status", "organisation_id", "status"),
        UniqueConstraint("organisation_id", "reference", name="uq_job_requisitions_org_reference"),
    )

    reference: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("departments.id", ondelete="SET NULL"))
    position_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("positions.id", ondelete="SET NULL"))
    hiring_manager_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="SET NULL"), index=True)
    headcount: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    employment_type: Mapped[EmploymentType] = mapped_column(
        str_enum(EmploymentType, "requisition_employment_type"), nullable=False)
    location: Mapped[str | None] = mapped_column(String(120))
    justification: Mapped[str] = mapped_column(Text, nullable=False)
    salary_min: Mapped[float | None] = mapped_column(Numeric(12, 2))
    salary_max: Mapped[float | None] = mapped_column(Numeric(12, 2))
    salary_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="GBP")
    target_start_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[RequisitionStatus] = mapped_column(
        str_enum(RequisitionStatus, "requisition_status"), nullable=False,
        default=RequisitionStatus.PENDING_APPROVAL)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True)
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("approvals.id", ondelete="SET NULL"))
    decision_note: Mapped[str | None] = mapped_column(Text)

    department: Mapped[Department | None] = relationship(lazy="joined")
    position: Mapped[Position | None] = relationship(lazy="joined")
    hiring_manager: Mapped[Employee | None] = relationship(lazy="joined")
    requested_by: Mapped[User | None] = relationship(lazy="joined")


class Vacancy(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    """The advertised role for an approved requisition."""

    __tablename__ = "vacancies"
    __table_args__ = (
        UniqueConstraint("requisition_id", name="uq_vacancies_requisition"),
        Index("ix_vacancies_org_status", "organisation_id", "status"),
    )

    requisition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("job_requisitions.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    requirements: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[VacancyStatus] = mapped_column(
        str_enum(VacancyStatus, "vacancy_status"), nullable=False, default=VacancyStatus.DRAFT)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closes_on: Mapped[date | None] = mapped_column(Date)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    requisition: Mapped[JobRequisition] = relationship(lazy="joined")


class Candidate(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "candidates"
    __table_args__ = (UniqueConstraint("organisation_id", "email", name="uq_candidates_org_email"),)

    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(40))
    location: Mapped[str | None] = mapped_column(String(120))
    linkedin_url: Mapped[str | None] = mapped_column(String(300))
    source: Mapped[CandidateSource] = mapped_column(
        str_enum(CandidateSource, "candidate_source"), nullable=False,
        default=CandidateSource.DIRECT)
    summary: Mapped[str | None] = mapped_column(Text)

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"


class Application(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("vacancy_id", "candidate_id", name="uq_applications_vacancy_candidate"),
        Index("ix_applications_vacancy_stage", "vacancy_id", "stage"),
    )

    vacancy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vacancies.id", ondelete="CASCADE"), nullable=False)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id", ondelete="CASCADE"), nullable=False,
        index=True)
    stage: Mapped[ApplicationStage] = mapped_column(
        str_enum(ApplicationStage, "application_stage"), nullable=False,
        default=ApplicationStage.APPLIED)
    stage_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    employee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="SET NULL"))

    candidate: Mapped[Candidate] = relationship(lazy="joined")
    vacancy: Mapped[Vacancy] = relationship(lazy="joined")


class ApplicationEvent(UUIDPrimaryKeyMixin, OrganisationScopedMixin, Base):
    """Append-only history of an application: stage moves and notes (e.g. interview feedback)."""

    __tablename__ = "application_events"
    __table_args__ = (Index("ix_application_events_application", "application_id", "recorded_at"),)

    application_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # stage_change | note
    from_stage: Mapped[str | None] = mapped_column(String(32))
    to_stage: Mapped[str | None] = mapped_column(String(32))
    note: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    recorded_by_label: Mapped[str] = mapped_column(String(200), nullable=False)
    recorded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
