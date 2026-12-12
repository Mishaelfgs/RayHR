"""The policy library: company documents HR has chosen to make searchable.

Guardrails:
  * Only company-wide documents can be added, and only by HR (``documents.manage``).
    Search returns passages from documents that are company-wide, not deleted and in
    effect today, so it shows nobody anything they couldn't already open.
  * A policy's versions replace one another on their dates: only the latest version whose
    date has come is searched, never an earlier one, even if the new one can't be read
    (HR is told instead, so an out-of-date rule is never presented as current).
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

from sqlalchemy import case, delete, func, literal_column, or_, select, text, true, update
from sqlalchemy.orm import Session, aliased

from app.core.errors import BusinessRuleError, ConflictError, NotFoundError, PermissionDeniedError
from app.database.session import SessionLocal, system_session
from app.knowledge import embeddings, ocr
from app.knowledge.extract import Extracted, Unreadable, extract, passages
from app.models import (
    AgentPolicy,
    Document,
    DocumentContent,
    KnowledgeChunk,
    KnowledgePolicy,
    KnowledgeSource,
    User,
)
from app.models.enums import ActorType, DocumentVisibility, KnowledgeStatus, NotificationSeverity
from app.models.knowledge import SEARCH_CONFIG
from app.services import audit, notifications
from app.services.attendance import local_date, org_tz
from app.services.audit import Actor

log = logging.getLogger(__name__)

S = KnowledgeStatus
MAX_ATTEMPTS = 3
LEASE = timedelta(minutes=20)        # a crashed worker's claim expires after this (longer
#                                      than text recognition may spend on a document)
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


# --- Policies and their versions -----------------------------------------------------------

CURRENT, SCHEDULED, SUPERSEDED = "current", "scheduled", "superseded"


def _order(src: KnowledgeSource) -> tuple[bool, date]:
    """Versions in the order they take effect: one with no date was in effect from the start."""
    return (src.effective_from is not None, src.effective_from or date.min)


@dataclass
class Version:
    source: KnowledgeSource
    number: int                 # 1 for the first version, in the order they take effect
    state: str                  # current, scheduled or superseded
    replaced_on: date | None    # when the next version takes over from this one


def _states(versions: list[KnowledgeSource], today_: date) -> list[Version]:
    ordered = sorted(versions, key=_order)
    current = None
    for v in ordered:
        if v.effective_from is None or v.effective_from <= today_:
            current = v
    out = []
    for i, v in enumerate(ordered):
        state = CURRENT if v is current else (
            SCHEDULED if v.effective_from and v.effective_from > today_ else SUPERSEDED)
        nxt = ordered[i + 1].effective_from if i + 1 < len(ordered) else None
        out.append(Version(v, i + 1, state, nxt))
    return out


def _live_sources(org_id: uuid.UUID):
    return (select(KnowledgeSource).join(KnowledgeSource.document)
            .where(KnowledgeSource.organisation_id == org_id, Document.deleted_at.is_(None)))


def versions_of(db: Session, org_id: uuid.UUID,
                policy_ids: set[uuid.UUID]) -> dict[uuid.UUID, list[Version]]:
    if not policy_ids:
        return {}
    rows = list(db.scalars(_live_sources(org_id).where(
        KnowledgeSource.policy_id.in_(policy_ids))))
    today_ = today(db, org_id)
    grouped: dict[uuid.UUID, list[KnowledgeSource]] = {p: [] for p in policy_ids}
    for r in rows:
        grouped[r.policy_id].append(r)
    return {p: _states(vs, today_) for p, vs in grouped.items()}


def list_policies(db: Session, actor: Actor) -> list[tuple[KnowledgePolicy, list[Version]]]:
    policies = list(db.scalars(select(KnowledgePolicy).where(
        KnowledgePolicy.organisation_id == actor.organisation_id)
        .order_by(func.lower(KnowledgePolicy.name))))
    versions = versions_of(db, actor.organisation_id, {p.id for p in policies})
    return [(p, versions[p.id]) for p in policies if versions[p.id]]


def _policy(db: Session, actor: Actor, policy_id: uuid.UUID, *,
            lock: bool = False) -> KnowledgePolicy:
    stmt = select(KnowledgePolicy).where(KnowledgePolicy.id == policy_id,
                                         KnowledgePolicy.organisation_id == actor.organisation_id)
    if lock:
        stmt = stmt.with_for_update()
    policy = db.scalar(stmt)
    if not policy:
        raise NotFoundError("Policy not found")
    return policy


def _clean_name(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise BusinessRuleError("Give the policy a name")
    if len(name) > 200:
        raise BusinessRuleError("A policy name can be at most 200 characters")
    return name


def _check_name(db: Session, org_id: uuid.UUID, name: str,
                policy_id: uuid.UUID | None = None) -> None:
    taken = db.scalar(select(KnowledgePolicy.id).where(
        KnowledgePolicy.organisation_id == org_id,
        func.lower(KnowledgePolicy.name) == name.lower(),
        KnowledgePolicy.id != policy_id if policy_id else true()))
    if taken:
        raise ConflictError(f"There's already a policy called {name!r}. Add this document "
                            "as a new version of it, or choose another name.")


def _new_policy(db: Session, actor: Actor, name: str) -> KnowledgePolicy:
    name = _clean_name(name)
    _check_name(db, actor.organisation_id, name)
    policy = KnowledgePolicy(organisation_id=actor.organisation_id, name=name)
    db.add(policy)
    db.flush()
    return policy


def _siblings(db: Session, policy_id: uuid.UUID, except_id: uuid.UUID | None,
              lock: bool = True) -> list[KnowledgeSource]:
    stmt = select(KnowledgeSource).where(KnowledgeSource.policy_id == policy_id)
    if except_id:
        stmt = stmt.where(KnowledgeSource.id != except_id)
    if lock:
        stmt = stmt.with_for_update(of=KnowledgeSource)
    return list(db.scalars(stmt))


def _check_date(policy: KnowledgePolicy, others: list[KnowledgeSource],
                effective_from: date | None, *, moving: bool = False) -> None:
    """Versions of a policy take effect on different days. No date means in effect from the
    start, so only the first version can have none."""
    for o in others:
        if o.effective_from == effective_from:
            raise ConflictError(
                f"Another version of {policy.name!r} already takes effect on "
                f"{effective_from:%-d %B %Y}" if effective_from else
                f"Another version of {policy.name!r} is already in effect from the start. "
                "Give this one the date it takes effect.")
    if effective_from is None and others and not moving:
        raise BusinessRuleError(
            "Only the first version of a policy can be in effect from the start. Give this "
            "version the date it takes effect (today's date to bring it in now).")


def _noted(src: KnowledgeSource, today_: date, now: datetime) -> None:
    """A version whose date has come is in effect; one dated later waits for the daily job."""
    if src.effective_from is None or src.effective_from <= today_:
        src.effect_noted_at = src.effect_noted_at or now
    else:
        src.effect_noted_at = None


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


# --- Managing the library -----------------------------------------------------------------

def list_sources(db: Session, actor: Actor) -> list[KnowledgeSource]:
    return list(db.scalars(
        select(KnowledgeSource).join(KnowledgeSource.document).join(KnowledgeSource.policy)
        .where(KnowledgeSource.organisation_id == actor.organisation_id,
               Document.deleted_at.is_(None))
        .order_by(func.lower(KnowledgePolicy.name),
                  KnowledgeSource.effective_from.asc().nulls_first())))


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
               effective_from: date | None, policy_id: uuid.UUID | None = None,
               policy_name: str | None = None) -> KnowledgeSource:
    """Add a company document to the library: as a new policy, or as a new version of one."""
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
    if policy_id:
        policy = _policy(db, actor, policy_id, lock=True)
        others = _siblings(db, policy.id, None)
        if effective_from is None and others:
            raise BusinessRuleError("Give the date this version takes effect: today's date "
                                    "to replace the version in effect now")
        _check_date(policy, others, effective_from)
        replacing = [v for v in _states(others, today(db, actor.organisation_id))
                     if v.state == CURRENT]
    else:
        policy, replacing = _new_policy(db, actor, policy_name or doc.title), []
    now = _now()
    src = KnowledgeSource(organisation_id=actor.organisation_id, document_id=doc.id,
                          policy_id=policy.id, effective_from=effective_from,
                          added_by_user_id=actor.id)
    _queue(src, now)
    _noted(src, today(db, actor.organisation_id), now)
    db.add(src)
    db.flush()
    src.document, src.policy = doc, policy
    version = f"a new version of {policy.name!r}" if policy_id else f"the policy {policy.name!r}"
    audit.record(db, actor, action="knowledge.source_added", category="documents",
                 summary=f"Added {doc.title!r} to the policy library as {version}",
                 entity_type="knowledge_source", entity_id=src.id,
                 details={"document_id": str(doc.id), "policy_id": str(policy.id),
                          "policy": policy.name, "effective_from": _iso(effective_from),
                          "replaces": replacing[0].source.document.title if replacing
                          else None})
    db.commit()
    return src


def set_effective_from(db: Session, actor: Actor, source_id: uuid.UUID,
                       effective_from: date | None) -> KnowledgeSource:
    _require_person(actor, "Changing a policy's effective date")
    src = _source(db, actor, source_id, lock=True)
    others = _siblings(db, src.policy_id, src.id)
    if effective_from != src.effective_from:
        if effective_from is None and any(o.effective_from is not None and src.effective_from
                                          and o.effective_from < src.effective_from
                                          for o in others):
            _check_date(src.policy, others, None)  # raises: it isn't the first version
        _check_date(src.policy, others, effective_from, moving=True)
    before = src.effective_from
    src.effective_from = effective_from
    _noted(src, today(db, actor.organisation_id), _now())
    audit.record(db, actor, action="knowledge.effective_date_changed", category="documents",
                 summary=f"Changed when {src.document.title!r} takes effect",
                 entity_type="knowledge_source", entity_id=src.id,
                 details={"policy": src.policy.name, "before": _iso(before),
                          "after": _iso(effective_from)})
    db.commit()
    return src


def move_source(db: Session, actor: Actor, source_id: uuid.UUID, *,
                policy_id: uuid.UUID | None, name: str | None) -> KnowledgeSource:
    """File a version under another policy, or make it a policy of its own."""
    _require_person(actor, "Moving a policy version")
    src = _source(db, actor, source_id, lock=True)
    old = src.policy
    if policy_id == old.id:
        raise BusinessRuleError(f"It's already a version of {old.name!r}")
    if policy_id:
        target = _policy(db, actor, policy_id, lock=True)
        _check_date(target, _siblings(db, target.id, src.id), src.effective_from, moving=True)
    else:
        target = _new_policy(db, actor, name or src.document.title)
    src.policy_id, src.policy = target.id, target
    db.flush()
    left = _siblings(db, old.id, src.id, lock=False)
    audit.record(db, actor, action="knowledge.version_moved", category="documents",
                 summary=f"Moved {src.document.title!r} from {old.name!r} to {target.name!r}",
                 entity_type="knowledge_source", entity_id=src.id,
                 details={"from": old.name, "to": target.name,
                          "removed_empty_policy": not left})
    if not left:
        db.delete(old)
    db.commit()
    return src


def rename_policy(db: Session, actor: Actor, policy_id: uuid.UUID, name: str) -> KnowledgePolicy:
    _require_person(actor, "Renaming a policy")
    policy = _policy(db, actor, policy_id, lock=True)
    name = _clean_name(name)
    if name == policy.name:
        return policy
    _check_name(db, actor.organisation_id, name, policy.id)
    before, policy.name = policy.name, name
    audit.record(db, actor, action="knowledge.policy_renamed", category="documents",
                 summary=f"Renamed the policy {before!r} to {name!r}",
                 entity_type="knowledge_policy", entity_id=policy.id,
                 details={"before": before, "after": name})
    db.commit()
    return policy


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
    others = _siblings(db, src.policy_id, src.id)
    today_ = today(db, src.organisation_id)
    was = {v.source.id: v.state for v in _states([*others, src], today_)}
    now_current = [v.source for v in _states(others, today_) if v.state == CURRENT]
    back = now_current[0].document.title if was[src.id] == CURRENT and now_current else None
    audit.record(db, actor, action="knowledge.source_removed", category="documents",
                 summary=f"Removed {src.document.title!r} from the policy library"
                         + (f": {back!r} is in effect again" if back else ""),
                 entity_type="knowledge_source", entity_id=src.id,
                 details={"document_id": str(src.document_id), "reason": why,
                          "chunks": src.chunk_count, "policy": src.policy.name,
                          "in_effect_again": back})
    policy = src.policy
    db.delete(src)  # its passages go with it (ON DELETE CASCADE)
    if not others:
        db.delete(policy)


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
    policies = db.scalar(select(func.count(func.distinct(KnowledgeSource.policy_id)))
                         .join(KnowledgeSource.document)
                         .where(KnowledgeSource.organisation_id == actor.organisation_id,
                                Document.deleted_at.is_(None))) or 0
    model = embedding_model(db, actor.organisation_id)
    return {"sources": sum(rows.values()), "policies": policies,
            **{s.value: rows.get(s, 0) for s in S},
            "search_mode": "hybrid" if model else "keyword", "embedding_model": model,
            "ai_allowed": ai_allowed(db, actor.organisation_id),
            "ocr": _ocr_status()}


def _ocr_status() -> dict:
    status = ocr.status()
    return {"available": status.available, "languages": status.languages,
            "reason": status.reason}


# --- Versions taking effect (the daily job) ------------------------------------------------

def _hr(db: Session, org_id: uuid.UUID) -> list[User]:
    return [u for u in db.scalars(select(User).where(User.organisation_id == org_id,
                                                     User.is_active))
            if "documents.manage" in u.permission_codes]


def note_versions(db: Session, actor: Actor, today_: date) -> list[dict]:
    """Record each version whose date has come since it was last checked, and tell HR which
    version of each policy is now in effect. Search doesn't wait for this: it uses the
    version in effect from midnight. Caller commits."""
    due = list(db.scalars(_live_sources(actor.organisation_id).where(
        KnowledgeSource.effect_noted_at.is_(None),
        KnowledgeSource.effective_from <= today_)
        .order_by(KnowledgeSource.effective_from).with_for_update(of=KnowledgeSource)))
    if not due:
        return []
    now = _now()
    versions = versions_of(db, actor.organisation_id, {s.policy_id for s in due})
    hr = _hr(db, actor.organisation_id)
    noted = []
    for src in due:
        src.effect_noted_at = now
        ordered = versions[src.policy_id]
        me = next(v for v in ordered if v.source.id == src.id)
        before = ordered[me.number - 2].source if me.number > 1 else None
        title, policy = src.document.title, src.policy.name
        if me.state != CURRENT:  # already replaced too (the job didn't run for a while)
            audit.record(db, actor, action="knowledge.version_in_effect", category="documents",
                         summary=f"{title!r} took effect for {policy!r} on "
                                 f"{src.effective_from:%-d %B %Y} and was replaced on "
                                 f"{me.replaced_on:%-d %B %Y}",
                         entity_type="knowledge_source", entity_id=src.id,
                         details={"policy": policy, "effective_from": _iso(src.effective_from),
                                  "replaced_on": _iso(me.replaced_on)})
            continue
        readable = src.status == S.READY and src.chunk_count > 0
        replacing = f", replacing {before.document.title!r}" if before else ""
        audit.record(db, actor, action="knowledge.version_in_effect", category="documents",
                     summary=f"{title!r} is now the version of {policy!r} in effect{replacing}",
                     entity_type="knowledge_source", entity_id=src.id,
                     details={"policy": policy, "effective_from": _iso(src.effective_from),
                              "replaces": before.document.title if before else None,
                              "searchable": readable})
        body = (f"{title} took effect on {src.effective_from:%-d %B %Y}"
                + (f", replacing {before.document.title}" if before else "") + ". ")
        if readable:
            body += "Policy search and the assistant now use it."
        elif src.status == S.QUEUED:
            body += ("It is still being read, so this policy has no searchable text until "
                     "that finishes. The earlier version is no longer searched.")
        else:
            body += (f"But it couldn't be read ({src.detail or 'no readable text'}), so this "
                     "policy has no searchable text. The earlier version is no longer "
                     "searched: add a readable copy as a version taking effect today.")
        for u in hr:
            notifications.notify(
                db, organisation_id=actor.organisation_id, user_id=u.id, category="documents",
                title=f"Policy updated: {policy}", body=body, link="/documents?tab=library",
                severity=NotificationSeverity.INFO if readable else NotificationSeverity.WARNING,
                email=not readable)
        noted.append({"policy": policy, "version": title, "searchable": readable})
    return noted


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


def _store(db: Session, src: KnowledgeSource, title: str, read: Extracted | Unreadable,
           now: datetime) -> None:
    """Save what reading the document found. Caller holds the source's lock and commits."""
    actor = _system(src.organisation_id)
    found = passages(read.blocks) if isinstance(read, Extracted) else []
    if isinstance(read, Extracted) and not found:
        read = Unreadable("No readable text was found.")
    if isinstance(read, Unreadable):
        db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.source_id == src.id))
        src.status, src.detail, src.chunk_count = S.UNSUPPORTED, str(read), 0
        src.next_attempt_at, src.indexed_at, src.needs_ocr = None, now, read.needs_ocr
        src.ocr_pages, src.ocr_confidence = 0, None
        audit.record(db, actor, action="knowledge.unsupported", category="documents",
                     summary=f"Couldn't read {title!r} for the policy library",
                     entity_type="knowledge_source", entity_id=src.id,
                     details={"reason": str(read)})
        return
    db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.source_id == src.id))
    db.add_all(KnowledgeChunk(organisation_id=src.organisation_id, source_id=src.id,
                              ordinal=i, heading=p.heading, page=p.page, text=p.text, ocr=p.ocr)
               for i, p in enumerate(found))
    src.status, src.detail, src.attempts = S.READY, read.note, 0
    src.chunk_count, src.page_count, src.indexed_at = len(found), read.pages, now
    src.ocr_pages, src.ocr_confidence, src.needs_ocr = \
        read.ocr_pages, read.ocr_confidence, read.needs_ocr
    src.embedding_model, src.embedding_error = None, None
    # Embeddings next, in their own step, if this organisation uses them.
    src.next_attempt_at = now if embedding_model(db, src.organisation_id) else None
    recognised = f", {read.ocr_pages} of them recognised from scanned pages" \
        if read.ocr_pages and read.pages else " recognised from an image" if read.ocr_pages \
        else ""
    audit.record(db, actor, action="knowledge.indexed", category="documents",
                 summary=f"Read {title!r} into {len(found)} searchable passages{recognised}",
                 entity_type="knowledge_source", entity_id=src.id,
                 details={"passages": len(found), "pages": read.pages,
                          "ocr_pages": read.ocr_pages, "ocr_confidence": read.ocr_confidence,
                          "not_searched": read.note})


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


def _lock(db: Session, source_id: uuid.UUID) -> KnowledgeSource | None:
    return db.scalar(select(KnowledgeSource).where(KnowledgeSource.id == source_id)
                     .with_for_update(of=KnowledgeSource))


def index_one(org_id: uuid.UUID, source_id: uuid.UUID, now: datetime) -> None:
    """Read a leased source, then embed it if that's due.

    Reading can take minutes when pages need text recognition, so the file is read with
    no transaction open. The result is kept only if the source is still waiting for this
    reading: removed, re-queued or re-leased meanwhile, it's dropped."""
    db = SessionLocal()
    db.info["org_id"] = org_id
    try:
        src = _lock(db, source_id)
        if not src:
            return
        if src.status == S.QUEUED:
            src.attempts += 1
            lease, doc = src.next_attempt_at, src.document
            data = db.scalar(select(DocumentContent.data)
                             .where(DocumentContent.document_id == doc.id))
            if doc.deleted_at is not None or data is None:
                src.status, src.detail, src.next_attempt_at = S.FAILED, "The file is no " \
                    "longer available.", None
                db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.source_id == src.id))
                src.chunk_count = 0
                db.commit()
                return
            title, content_type = doc.title, doc.content_type
            db.commit()  # nothing is held while the document is read
            try:
                read: Extracted | Unreadable = extract(data, content_type)
            except Unreadable as exc:
                read = exc
            except Exception:  # noqa: BLE001 - recorded, and retried a few times
                log.exception("reading a policy document failed", extra={"source": str(source_id)})
                src = _lock(db, source_id)
                if src is not None and src.status == S.QUEUED and src.next_attempt_at == lease:
                    if src.attempts >= MAX_ATTEMPTS:
                        src.status, src.next_attempt_at = S.FAILED, None
                        src.detail = "The document couldn't be read. Try again, or upload a " \
                                     "new copy."
                    else:
                        src.next_attempt_at = now + RETRY
                db.commit()
                return
            src = _lock(db, source_id)
            if src is None or src.status != S.QUEUED or src.next_attempt_at != lease:
                db.commit()  # this reading is out of date
                return
            _store(db, src, title, read, now)
            db.commit()
        else:
            db.commit()
        if src.status == S.READY and src.next_attempt_at is not None:
            _embed(org_id, source_id, now)
    finally:
        db.close()


def queue_ocr(now: datetime) -> int:
    """Once text recognition is available, read again the documents that waited for it."""
    if not ocr.status().available:
        return 0
    with system_session() as db:
        count = db.execute(text("""
            UPDATE knowledge_sources SET status = 'queued', next_attempt_at = :now,
                   attempts = 0, needs_ocr = false
            WHERE needs_ocr AND status IN ('unsupported', 'ready')
        """), {"now": now}).rowcount
        db.commit()
    return count


def index_due(now: datetime, limit: int = 5) -> int:
    queue_ocr(now)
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
    policy: str = ""
    changes_on: date | None = None  # a new version of the policy takes effect then
    ocr: bool = False               # recognised from a scanned page: may contain misreadings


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


def _replaced(on: date):
    """True for a version that a later version of its policy has replaced by this date."""
    newer = aliased(KnowledgeSource)
    return (select(newer.id).where(
        newer.policy_id == KnowledgeSource.policy_id, newer.id != KnowledgeSource.id,
        newer.effective_from <= on,
        or_(KnowledgeSource.effective_from.is_(None),
            newer.effective_from > KnowledgeSource.effective_from)).exists())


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
                       KnowledgeSource.effective_from <= now),
                   ~_replaced(now)))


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
    later = aliased(KnowledgeSource)
    next_version = (select(func.min(later.effective_from))
                    .where(later.policy_id == KnowledgeSource.policy_id,
                           later.effective_from > today(db, org_id)).scalar_subquery())
    rows = {r.id: r for r in db.execute(
        select(KnowledgeChunk.id, KnowledgeChunk.heading, KnowledgeChunk.page,
               KnowledgeChunk.text, Document.id.label("document_id"), Document.title,
               KnowledgeSource.effective_from, KnowledgePolicy.name.label("policy"),
               next_version.label("changes_on"), KnowledgeChunk.ocr)
        .join(KnowledgeSource, KnowledgeSource.id == KnowledgeChunk.source_id)
        .join(Document, Document.id == KnowledgeSource.document_id)
        .join(KnowledgePolicy, KnowledgePolicy.id == KnowledgeSource.policy_id)
        .where(KnowledgeChunk.id.in_(best)))}
    hits = [Hit(c, rows[c].document_id, rows[c].title, rows[c].heading, rows[c].page,
                rows[c].text, rows[c].effective_from, round(scores[c], 6), rows[c].policy,
                rows[c].changes_on, rows[c].ocr)
            for c in best if c in rows]
    return Results(hits, mode, note)
