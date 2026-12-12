import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

from app.models.enums import KnowledgeStatus
from app.schemas.common import ORMModel


class SourceInput(BaseModel):
    document_id: uuid.UUID
    # When the policy takes effect. Empty: it's in effect now.
    effective_from: date | None = None


class EffectiveInput(BaseModel):
    effective_from: date | None = None


class SourceRead(ORMModel):
    id: uuid.UUID
    document_id: uuid.UUID
    effective_from: date | None
    status: KnowledgeStatus
    detail: str | None
    chunk_count: int
    page_count: int | None
    embedding_model: str | None
    embedding_error: str | None
    indexed_at: datetime | None
    created_at: datetime
    # Filled in from the document.
    title: str = ""
    filename: str = ""
    content_type: str = ""
    in_effect: bool = True


class LibrarySummary(BaseModel):
    sources: int
    queued: int
    ready: int
    unsupported: int
    failed: int
    search_mode: Literal["hybrid", "keyword"]
    embedding_model: str | None
    ai_allowed: bool


class SearchHit(BaseModel):
    document_id: uuid.UUID
    title: str
    heading: str | None
    page: int | None
    text: str
    effective_from: date | None
    score: float


class SearchResults(BaseModel):
    query: str
    mode: Literal["hybrid", "keyword"]
    note: str | None
    hits: list[SearchHit]
