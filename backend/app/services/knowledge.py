"""The policy library: company documents HR has chosen to make searchable.

Guardrails:
  * Only company-wide documents can be added, and only by HR (``documents.manage``).
    Search returns passages from documents that are company-wide, not deleted and in
    effect today, so it shows nobody anything they couldn't already open.
  * Text is read in the worker, never during a request, with limits on size and pages.
    A file without readable text (a scan, an image, a spreadsheet) is marked unsupported
    with the reason; nothing is guessed.
  * Keyword search always works. Meaning-based search is added only when an embedding
    model and the AI key are configured and the organisation hasn't turned the AI off;
    only then is document text sent to the provider, and the audit trail says so.
  * Ranking and fusion are deterministic. The search never writes anything.
"""

import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import case, delete, func, literal_column, or_, select, text, update
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleError, ConflictError, NotFoundError, PermissionDeniedError
from app.database.session import SessionLocal, system_session
from app.knowledge import embeddings
from app.knowledge.extract import Unreadable, extract, passages
from app.models import AgentPolicy, Document, DocumentContent, KnowledgeChunk, KnowledgeSource
from app.models.enums import ActorType, DocumentVisibility, KnowledgeStatus
from app.models.knowledge import SEARCH_CONFIG
from app.services import audit
from app.services.attendance import local_date, org_tz
from app.services.audit import Actor

log = logging.getLogger(__name__)

S = KnowledgeStatus
MAX_ATTEMPTS = 3
LEASE = timedelta(minutes=10)        # a crashed worker's claim expires after this
RETRY = timedelta(minutes=2)         # reading failed unexpectedly: try again after this
EMBED_RETRY = timedelta(hours=1)     # the provider failed: keyword search meanwhile
QUERY_TIMEOUT = 10.0                 # seconds to embed a search query before giving up
RRF_K = 60                           # reciprocal rank fusion constant
CANDIDATES = 20                      # results taken from each method before fusing
MAX_DISTANCE = 0.8                   # cosine distance beyond which a passage isn't related
MAX_QUERY_WORDS = 16
_WORD = re.compile(r"[^\W_]+")


def _now() -> datetime:
    return datetime.now(UTC)


def today(db: Session, org_id: uuid.UUID) -> date:
    return local_date(_now(), org_tz(db, org_id))


def _require_person(actor: Actor, what: str) -> None:
    if actor.type != ActorType.USER:
        raise PermissionDeniedError(f"{what} is for people; automated actors cannot do it")


def ai_allowed(db: Session, org_id: uuid.UUID) -> bool:
    """The organisation hasn't turned the AI off (no policy row means on)."""
    enabled = db.scalar(select(AgentPolicy.enabled).where(AgentPolicy.organisation_id == org_id))
    return enabled is None or enabled


def embedding_model(db: Session, org_id: uuid.UUID) -> str | None:
    """The model used for this organisation's library, or None for keyword search only."""
    model = embeddings.model()
    return model if model and ai_allowed(db, org_id) else None


# --- Managing the library -----------------------------------------------------------------

def list_sources(db: Session, actor: Actor) -> list[KnowledgeSource]:
    return list(db.scalars(
        select(KnowledgeSource).join(KnowledgeSource.document)
        .where(KnowledgeSource.organisation_id == actor.organisation_id,
               Document.deleted_at.is_(None))
        .order_by(Document.title, KnowledgeSource.created_at)))


def _source(db: Session, actor: Actor, source_id: uuid.UUID, *,
            lock: bool = False) -> KnowledgeSource:
    stmt = select(KnowledgeSource).where(KnowledgeSource.id == source_id,
                                         KnowledgeSource.organisation_id == actor.organisation_id)
    if lock:
        stmt = stmt.with_for_update(of=KnowledgeSource)
    src = db.scalar(stmt)
    if not src or src.document.deleted_at is not None:
        raise NotFoundError("This document isn't in the policy library")
    return src


def _queue(src: KnowledgeSource, now: datetime) -> None:
    src.status, src.detail, src.attempts, src.next_attempt_at = S.QUEUED, None, 0, now


def add_source(db: Session, actor: Actor, *, document_id: uuid.UUID,
               effective_from: date | None) -> KnowledgeSource:
    _require_person(actor, "Adding a document to the policy library")
    doc = db.scalar(select(Document).where(Document.id == document_id,
                                           Document.organisation_id == actor.organisation_id,
                                           Document.deleted_at.is_(None)))
    if not doc:
        raise NotFoundError("Document not found")
    if doc.visibility != DocumentVisibility.COMPANY:
        raise BusinessRuleError("Only company-wide documents can go in the policy library: "
                                "everyone can search it")
    exists = db.scalar(select(KnowledgeSource.id).where(
        KnowledgeSource.organisation_id == actor.organisation_id,
        KnowledgeSource.document_id == doc.id))
    if exists:
        raise ConflictError("This document is already in the policy library")
    src = KnowledgeSource(organisation_id=actor.organisation_id, document_id=doc.id,
                          effective_from=effective_from, added_by_user_id=actor.id)
    _queue(src, _now())
    db.add(src)
    db.flush()
    src.document = doc
    audit.record(db, actor, action="knowledge.source_added", category="documents",
                 summary=f"Added {doc.title!r} to the policy library",
                 entity_type="knowledge_source", entity_id=src.id,
                 details={"document_id": str(doc.id),
                          "effective_from": effective_from.isoformat() if effective_from
                          else None})
    db.commit()
    return src


def set_effective_from(db: Session, actor: Actor, source_id: uuid.UUID,
                       effective_from: date | None) -> KnowledgeSource:
    _require_person(actor, "Changing a policy's effective date")
    src = _source(db, actor, source_id, lock=True)
    before = src.effective_from
    src.effective_from = effective_from
    audit.record(db, actor, action="knowledge.effective_date_changed", category="documents",
                 summary=f"Changed when {src.document.title!r} takes effect",
                 entity_type="knowledge_source", entity_id=src.id,
                 details={"before": before.isoformat() if before else None,
                          "after": effective_from.isoformat() if effective_from else None})
    db.commit()
    return src


def reindex(db: Session, actor: Actor, source_id: uuid.UUID) -> KnowledgeSource:
    """Read the document again. Its current passages stay searchable until that's done."""
    _require_person(actor, "Re-reading a document")
    src = _source(db, actor, source_id, lock=True)
    if src.status == S.QUEUED:
        raise ConflictError("This document is already waiting to be read")
    _queue(src, _now())
    audit.record(db, actor, action="knowledge.reindex_requested", category="documents",
                 summary=f"Asked for {src.document.title!r} to be read again",
                 entity_type="knowledge_source", entity_id=src.id)
    db.commit()
    return src


def _remove(db: Session, actor: Actor, src: KnowledgeSource, why: str) -> None:
    audit.record(db, actor, action="knowledge.source_removed", category="documents",
                 summary=f"Removed {src.document.title!r} from the policy library",
                 entity_type="knowledge_source", entity_id=src.id,
                 details={"document_id": str(src.document_id), "reason": why,
                          "chunks": src.chunk_count})
    db.delete(src)  # its passages go with it (ON DELETE CASCADE)


def remove(db: Session, actor: Actor, source_id: uuid.UUID) -> None:
    _require_person(actor, "Removing a document from the policy library")
    _remove(db, actor, _source(db, actor, source_id, lock=True), "removed from the library")
    db.commit()


def document_deleted(db: Session, actor: Actor, document_id: uuid.UUID) -> None:
    """The document itself was deleted: its passages go too. Caller commits."""
    src = db.scalar(select(KnowledgeSource).where(
        KnowledgeSource.organisation_id == actor.organisation_id,
        KnowledgeSource.document_id == document_id).with_for_update(of=KnowledgeSource))
    if src:
        _remove(db, actor, src, "the document was deleted")


def in_library(db: Session, org_id: uuid.UUID, document_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    if not document_ids:
        return set()
    return set(db.scalars(select(KnowledgeSource.document_id).where(
        KnowledgeSource.organisation_id == org_id,
        KnowledgeSource.document_id.in_(document_ids))))


def summary(db: Session, actor: Actor) -> dict:
    rows = dict(db.execute(select(KnowledgeSource.status, func.count())
                           .join(KnowledgeSource.document)
                           .where(KnowledgeSource.organisation_id == actor.organisation_id,
                                  Document.deleted_at.is_(None))
                           .group_by(KnowledgeSource.status)).all())
    model = embedding_model(db, actor.organisation_id)
    return {"sources": sum(rows.values()), **{s.value: rows.get(s, 0) for s in S},
            "search_mode": "hybrid" if model else "keyword", "embedding_model": model,
            "ai_allowed": ai_allowed(db, actor.organisation_id)}


# --- Reading documents (the worker) -------------------------------------------------------

def claim(now: datetime, limit: int = 5) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Lease sources due for reading, or for embeddings, to this worker."""
    with system_session() as db:
        rows = db.execute(text("""
            UPDATE knowledge_sources SET next_attempt_at = :lease
            WHERE id IN (
                SELECT id FROM knowledge_sources
                WHERE status IN ('queued', 'ready') AND next_attempt_at <= :now
                ORDER BY next_attempt_at
                LIMIT :limit
                FOR UPDATE SKIP LOCKED)
            RETURNING id, organisation_id
        """), {"now": now, "lease": now + LEASE, "limit": limit}).all()
        db.commit()
    return [(r[0], r[1]) for r in rows]


def queue_embeddings(now: datetime) -> int:
    """When an embedding model is configured, queue every ready source that hasn't been
    embedded with it (a model newly set, or changed) in organisations using the AI."""
    model = embeddings.model()
    if model is None:
        return 0
    with system_session() as db:
        count = db.execute(text("""
            UPDATE knowledge_sources s SET next_attempt_at = :now
            WHERE s.status = 'ready' AND s.next_attempt_at IS NULL AND s.chunk_count > 0
              AND s.embedding_model IS DISTINCT FROM :model
              AND s.embedding_error IS NULL
              AND NOT EXISTS (SELECT 1 FROM agent_policies p
                              WHERE p.organisation_id = s.organisation_id AND NOT p.enabled)
        """), {"now": now, "model": model}).rowcount
        db.commit()
    return count


def _system(org_id: uuid.UUID) -> Actor:
    return Actor.system(org_id, "Policy library")


def _read(db: Session, src: KnowledgeSource, now: datetime) -> None:
    """Read the document into passages. Caller holds the source's lock and commits."""
    actor = _system(src.organisation_id)
    doc = src.document
    data = db.scalar(select(DocumentContent.data).where(DocumentContent.document_id == doc.id))
    title = doc.title
    if doc.deleted_at is not None or data is None:
        src.status, src.detail, src.next_attempt_at = S.FAILED, "The file is no longer " \
            "available.", None
        db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.source_id == src.id))
        src.chunk_count = 0
        return
    try:
        blocks, pages = extract(data, doc.content_type)
        found = passages(blocks)
        if not found:
            raise Unreadable("No readable text was found.")
    except Unreadable as exc:
        db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.source_id == src.id))
        src.status, src.detail, src.chunk_count = S.UNSUPPORTED, str(exc), 0
        src.next_attempt_at, src.indexed_at = None, now
        audit.record(db, actor, action="knowledge.unsupported", category="documents",
                     summary=f"Couldn't read {title!r} for the policy library",
                     entity_type="knowledge_source", entity_id=src.id,
                     details={"reason": str(exc)})
        return
    db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.source_id == src.id))
    db.add_all(KnowledgeChunk(organisation_id=src.organisation_id, source_id=src.id,
                              ordinal=i, heading=p.heading, page=p.page, text=p.text)
               for i, p in enumerate(found))
    src.status, src.detail, src.attempts = S.READY, None, 0
    src.chunk_count, src.page_count, src.indexed_at = len(found), pages, now
    src.embedding_model, src.embedding_error = None, None
    # Embeddings next, in their own step, if this organisation uses them.
    src.next_attempt_at = now if embedding_model(db, src.organisation_id) else None
    audit.record(db, actor, action="knowledge.indexed", category="documents",
                 summary=f"Read {title!r} into {len(found)} searchable passages",
                 entity_type="knowledge_source", entity_id=src.id,
                 details={"passages": len(found), "pages": pages})


def _embed(org_id: uuid.UUID, source_id: uuid.UUID, now: datetime) -> None:
    """Embed a ready source's passages. The provider is called with no transaction open."""
    db = SessionLocal()
    db.info["org_id"] = org_id
    try:
        src = db.get(KnowledgeSource, source_id)
        model = embedding_model(db, org_id) if src else None
        if not src or src.status != S.READY or model is None:
            if src:
                src.next_attempt_at = None
            db.commit()
            return
        indexed_at = src.indexed_at
        rows = db.execute(select(KnowledgeChunk.id, KnowledgeChunk.heading, KnowledgeChunk.text)
                          .where(KnowledgeChunk.source_id == src.id)
                          .order_by(KnowledgeChunk.ordinal)).all()
        title = src.document.title
        db.commit()  # nothing is held while the provider works
        try:
            vectors = embeddings.embed([f"{title}\n{h or ''}\n{t}" for _, h, t in rows])
            error = None
        except embeddings.EmbeddingError as exc:
            vectors, error = None, str(exc)
        src = db.scalar(select(KnowledgeSource).where(KnowledgeSource.id == source_id)
                        .with_for_update(of=KnowledgeSource))
        if not src or src.status != S.READY or src.indexed_at != indexed_at:
            db.commit()  # removed or re-read meanwhile: these vectors are stale
            return
        actor = _system(org_id)
        if vectors is None:
            src.embedding_error, src.next_attempt_at = error, now + EMBED_RETRY
            audit.record(db, actor, action="knowledge.embedding_failed", category="documents",
                         summary=f"Meaning-based search isn't available yet for {title!r}",
                         entity_type="knowledge_source", entity_id=src.id,
                         details={"model": model, "error": error})
        else:
            for (chunk_id, _, _), vector in zip(rows, vectors, strict=True):
                db.execute(update(KnowledgeChunk).where(KnowledgeChunk.id == chunk_id)
                           .values(embedding=vector))
            src.embedding_model, src.embedding_error, src.next_attempt_at = model, None, None
            audit.record(db, actor, action="knowledge.embedded", category="documents",
                         summary=f"Sent {title!r} to the AI provider for meaning-based search",
                         entity_type="knowledge_source", entity_id=src.id,
                         details={"model": model, "passages": len(rows)})
        db.commit()
    finally:
        db.close()


def index_one(org_id: uuid.UUID, source_id: uuid.UUID, now: datetime) -> None:
    db = SessionLocal()
    db.info["org_id"] = org_id
    try:
        src = db.scalar(select(KnowledgeSource).where(KnowledgeSource.id == source_id)
                        .with_for_update(of=KnowledgeSource))
        if not src:
            return
        if src.status == S.QUEUED:
            src.attempts += 1
            try:
                _read(db, src, now)
                db.commit()
            except Exception:  # noqa: BLE001 - recorded, and retried a few times
                log.exception("reading a policy document failed", extra={"source": str(source_id)})
                db.rollback()
                src = db.scalar(select(KnowledgeSource).where(KnowledgeSource.id == source_id)
                                .with_for_update(of=KnowledgeSource))
                if src is None:
                    return
                if src.attempts >= MAX_ATTEMPTS:
                    src.status, src.next_attempt_at = S.FAILED, None
                    src.detail = "The document couldn't be read. Try again, or upload a new copy."
                else:
                    src.next_attempt_at = now + RETRY
                db.commit()
                return
        else:
            db.commit()
        if src.status == S.READY and src.next_attempt_at is not None:
            _embed(org_id, source_id, now)
    finally:
        db.close()


def index_due(now: datetime, limit: int = 5) -> int:
    queue_embeddings(now)
    claimed = claim(now, limit)
    for source_id, org_id in claimed:
        try:
            index_one(org_id, source_id, now)
        except Exception:  # noqa: BLE001 - the lease expires and it's tried again
            log.exception("policy library indexing crashed", extra={"source": str(source_id)})
    return len(claimed)


# --- Search -------------------------------------------------------------------------------

@dataclass
class Hit:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    title: str
    heading: str | None
    page: int | None
    text: str
    effective_from: date | None
    score: float


@dataclass
class Results:
    hits: list[Hit]
    mode: str             # "hybrid" or "keyword"
    note: str | None = None


def _ts_query(q: str):
    """Any of the query's words, so a question finds passages that answer part of it."""
    words = list(dict.fromkeys(w.lower() for w in _WORD.findall(q)))[:MAX_QUERY_WORDS]
    if not words:
        return None
    return func.websearch_to_tsquery(literal_column(f"'{SEARCH_CONFIG}'::regconfig"),
                                     " or ".join(words))


def _base(db: Session, org_id: uuid.UUID):
    now = today(db, org_id)
    return (select(KnowledgeChunk.id)
            .join(KnowledgeSource, KnowledgeSource.id == KnowledgeChunk.source_id)
            .join(Document, Document.id == KnowledgeSource.document_id)
            .where(KnowledgeChunk.organisation_id == org_id,
                   KnowledgeSource.status.in_((S.READY, S.QUEUED)),
                   Document.deleted_at.is_(None),
                   Document.visibility == DocumentVisibility.COMPANY,
                   or_(KnowledgeSource.effective_from.is_(None),
                       KnowledgeSource.effective_from <= now)))


def search(db: Session, org_id: uuid.UUID, query: str, *, limit: int = 6) -> Results:
    query = " ".join(query.split())[:500]
    ranked: list[list[uuid.UUID]] = []
    tsq = _ts_query(query)
    if tsq is not None:
        rank = func.ts_rank_cd(KnowledgeChunk.search, tsq)
        ranked.append(list(db.scalars(
            _base(db, org_id).where(KnowledgeChunk.search.op("@@")(tsq))
            .order_by(rank.desc(), KnowledgeChunk.id).limit(CANDIDATES))))
    mode, note = "keyword", None
    model = embedding_model(db, org_id)
    if model and query:
        try:
            [vector] = embeddings.embed([query], timeout=QUERY_TIMEOUT)
        except embeddings.EmbeddingError as exc:
            note = f"Meaning-based search is unavailable right now, so this is keyword " \
                   f"search only. {exc}"
        else:
            mode = "hybrid"
            # CASE, so a vector of another size is never compared (that would be an error).
            distance = case((func.vector_dims(KnowledgeChunk.embedding) == len(vector),
                             KnowledgeChunk.embedding.cosine_distance(vector)))
            ranked.append(list(db.scalars(
                _base(db, org_id).where(KnowledgeSource.embedding_model == model,
                                        KnowledgeChunk.embedding.is_not(None),
                                        distance <= MAX_DISTANCE)
                .order_by(distance, KnowledgeChunk.id).limit(CANDIDATES))))
    scores: dict[uuid.UUID, float] = {}
    for ids in ranked:
        for position, chunk_id in enumerate(ids, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (RRF_K + position)
    best = sorted(scores, key=lambda c: (-scores[c], str(c)))[:limit]
    if not best:
        return Results([], mode, note)
    rows = {r.id: r for r in db.execute(
        select(KnowledgeChunk.id, KnowledgeChunk.heading, KnowledgeChunk.page,
               KnowledgeChunk.text, Document.id.label("document_id"), Document.title,
               KnowledgeSource.effective_from)
        .join(KnowledgeSource, KnowledgeSource.id == KnowledgeChunk.source_id)
        .join(Document, Document.id == KnowledgeSource.document_id)
        .where(KnowledgeChunk.id.in_(best)))}
    hits = [Hit(c, rows[c].document_id, rows[c].title, rows[c].heading, rows[c].page,
                rows[c].text, rows[c].effective_from, round(scores[c], 6))
            for c in best if c in rows]
    return Results(hits, mode, note)
