"""Documents: files about an employee or for the whole company, and HR letter templates.

File content lives in its own table so listing never loads it, under the same row-level
security as everything else. Deleting a document removes its content and keeps the
metadata (who, when, why) for the audit trail.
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
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, OrganisationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._types import str_enum
from app.models.enums import DocumentCategory, DocumentSource, DocumentVisibility
from app.models.people import Employee


class DocumentTemplate(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "document_templates"
    __table_args__ = (
        UniqueConstraint("organisation_id", "name", name="uq_document_templates_org_name"),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[DocumentCategory] = mapped_column(
        str_enum(DocumentCategory, "document_category"), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False,
                                      comment="Plain text with {{placeholders}} from a fixed list")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))


class Document(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint("(employee_id IS NULL) = (visibility = 'company')",
                        name="company_docs_have_no_employee"),
        CheckConstraint("size_bytes >= 0", name="size_non_negative"),
        Index("ix_documents_org_employee", "organisation_id", "employee_id"),
    )

    employee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[DocumentCategory] = mapped_column(
        str_enum(DocumentCategory, "document_category"), nullable=False)
    visibility: Mapped[DocumentVisibility] = mapped_column(
        str_enum(DocumentVisibility, "document_visibility"), nullable=False)
    source: Mapped[DocumentSource] = mapped_column(
        str_enum(DocumentSource, "document_source"), nullable=False)
    template_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("document_templates.id", ondelete="SET NULL"))
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    requires_acknowledgement: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    expires_on: Mapped[date | None] = mapped_column(Date)
    uploaded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    delete_reason: Mapped[str | None] = mapped_column(Text)

    employee: Mapped[Employee | None] = relationship(lazy="joined")


class DocumentContent(OrganisationScopedMixin, Base):
    """The file itself. Removed when the document is deleted."""

    __tablename__ = "document_contents"

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class DocumentAcknowledgement(UUIDPrimaryKeyMixin, OrganisationScopedMixin, Base):
    """An employee confirming they have read a document. Append-only."""

    __tablename__ = "document_acknowledgements"
    __table_args__ = (UniqueConstraint("document_id", "employee_id",
                                       name="uq_document_acknowledgements_doc_emp"),)

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False,
        index=True)
    employee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id", ondelete="CASCADE"), nullable=False,
        index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
