"""The policy library: company documents read into passages that can be searched.

A policy (the leave policy, the handbook) has one or more versions. Each version is a
source: one company-wide document that HR added to the library, with the date it takes
effect. On any day the policy's version in effect is the latest one whose date has come,
and only that version is searched: earlier ones are history, later ones are scheduled.

The worker reads each source into chunks: passages of a few paragraphs with the page or
section they came from, so every search result can cite its place. Scanned pages and
images are read by text recognition on the server; their chunks say so, because a
recognised character can be wrong. Chunks carry a
full-text index and, when an embedding model is configured, an embedding for
meaning-based search (pgvector). All three tables are under row-level security.
"""

import uuid
from datetime import date, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, OrganisationScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.models._types import str_enum
from app.models.documents import Document
from app.models.enums import KnowledgeStatus

# One text-search configuration for every organisation, kept in step with the generated
# column below and the queries in services/knowledge.py.
SEARCH_CONFIG = "english"


class KnowledgePolicy(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    """A policy whose versions replace one another on the dates they take effect."""

    __tablename__ = "knowledge_policies"
    __table_args__ = (
        UniqueConstraint("organisation_id", "name", name="uq_knowledge_policies_name"),
    )

    name: Mapped[str] = mapped_column(String(200), nullable=False)


class KnowledgeSource(UUIDPrimaryKeyMixin, OrganisationScopedMixin, TimestampMixin, Base):
    __tablename__ = "knowledge_sources"
    __table_args__ = (
        UniqueConstraint("organisation_id", "document_id", name="uq_knowledge_sources_document"),
        # Two versions of a policy can't take effect on the same day, and only one can have
        # no date (in effect from the start).
        UniqueConstraint("policy_id", "effective_from", name="uq_knowledge_sources_version",
                         postgresql_nulls_not_distinct=True),
        Index("ix_knowledge_sources_status", "status", "next_attempt_at"),
    )

    policy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("knowledge_policies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    effective_from: Mapped[date | None] = mapped_column(Date)
    status: Mapped[KnowledgeStatus] = mapped_column(
        str_enum(KnowledgeStatus, "knowledge_status"), nullable=False,
        default=KnowledgeStatus.QUEUED)
    detail: Mapped[str | None] = mapped_column(Text)  # why it's unsupported or failed
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    page_count: Mapped[int | None] = mapped_column(Integer)
    # Pages read by text recognition, and Tesseract's mean confidence in their words.
    ocr_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=0,
                                           server_default="0")
    ocr_confidence: Mapped[int | None] = mapped_column(SmallInteger)
    # Scanned pages that couldn't be read because text recognition isn't available here:
    # read again once it is.
    needs_ocr: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                            server_default="false")
    # The model this source's embeddings came from; None while it's keyword-only.
    embedding_model: Mapped[str | None] = mapped_column(String(120))
    embedding_error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    added_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    # When RayHR recorded that this version took effect (and told HR). Versions added or
    # dated in the past are noted at once; scheduled ones by the daily job on their date.
    effect_noted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    document: Mapped[Document] = relationship(lazy="joined")
    policy: Mapped[KnowledgePolicy] = relationship(lazy="joined")


class KnowledgeChunk(UUIDPrimaryKeyMixin, OrganisationScopedMixin, Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        UniqueConstraint("source_id", "ordinal", name="uq_knowledge_chunks_ordinal"),
        CheckConstraint("char_length(text) > 0", name="text_not_empty"),
        Index("ix_knowledge_chunks_search", "search", postgresql_using="gin"),
    )

    source_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("knowledge_sources.id", ondelete="CASCADE"),
        nullable=False, index=True)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    heading: Mapped[str | None] = mapped_column(String(300))
    page: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    ocr: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                      server_default="false")  # recognised from a scan
    search: Mapped[str] = mapped_column(
        TSVECTOR, Computed(f"to_tsvector('{SEARCH_CONFIG}', coalesce(heading, '') || ' ' || text)",
                           persisted=True))
    # Any dimension: models differ, and a library is small enough to search exactly.
    embedding: Mapped[list[float] | None] = mapped_column(Vector())
