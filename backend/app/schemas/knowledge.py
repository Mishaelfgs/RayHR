import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.enums import KnowledgeStatus
from app.schemas.common import ORMModel


class SourceInput(BaseModel):
    document_id: uuid.UUID
    # When this version takes effect. Empty: it's in effect now (a new policy only).
    effective_from: date | None = None
    # A new version of this policy; without it the document becomes a policy of its own,
    # named policy_name or, by default, after the document.
    policy_id: uuid.UUID | None = None
    policy_name: str | None = Field(default=None, max_length=200)


class MoveInput(BaseModel):
    """File a version under another policy (policy_id), or make it a new one (name)."""
    policy_id: uuid.UUID | None = None
    name: str | None = Field(default=None, max_length=200)


class PolicyInput(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class EffectiveInput(BaseModel):
    effective_from: date | None = None


VersionState = Literal["current", "scheduled", "superseded"]


class SourceRead(ORMModel):
    id: uuid.UUID
    document_id: uuid.UUID
    policy_id: uuid.UUID
    effective_from: date | None
    status: KnowledgeStatus
    detail: str | None
    chunk_count: int
    page_count: int | None
    ocr_pages: int                     # read by text recognition
    ocr_confidence: int | None         # Tesseract's mean confidence in them, 0-100
    embedding_model: str | None
    embedding_error: str | None
    indexed_at: datetime | None
    created_at: datetime
    # Filled in from the document.
    title: str = ""
    filename: str = ""
    content_type: str = ""
    # Its place among the policy's versions, from the dates they take effect.
    policy_name: str = ""
    version: int = 1
    state: VersionState = "current"
    in_effect: bool = True             # it's the version searched today
    replaced_on: date | None = None    # when the next version takes over from it


class PolicyRead(BaseModel):
    id: uuid.UUID
    name: str
    versions: list[SourceRead]         # in the order they take effect


class OcrStatus(BaseModel):
    """Whether scanned pages and images can be read on this server."""
    available: bool
    languages: list[str]
    reason: str | None


class LibrarySummary(BaseModel):
    sources: int
    policies: int
    queued: int
    ready: int
    unsupported: int
    failed: int
    search_mode: Literal["hybrid", "keyword"]
    embedding_model: str | None
    ai_allowed: bool
    ocr: OcrStatus


class SearchHit(BaseModel):
    document_id: uuid.UUID
    title: str
    heading: str | None
    page: int | None
    text: str
    effective_from: date | None
    score: float
    policy: str
    changes_on: date | None            # a new version of the policy takes effect then
    ocr: bool                          # recognised from a scanned page


class SearchResults(BaseModel):
    query: str
    mode: Literal["hybrid", "keyword"]
    note: str | None
    hits: list[SearchHit]
