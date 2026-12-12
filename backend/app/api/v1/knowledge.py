import uuid
from dataclasses import asdict

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import Principal, require, require_any
from app.schemas.knowledge import (
    EffectiveInput,
    LibrarySummary,
    MoveInput,
    PolicyInput,
    PolicyRead,
    SearchHit,
    SearchResults,
    SourceInput,
    SourceRead,
)
from app.services import knowledge as svc

router = APIRouter(prefix="/knowledge", tags=["knowledge"])
Reader = Depends(require_any("documents.access", "documents.manage"))
Manager = Depends(require("documents.manage"))


def _one(s, v: svc.Version) -> SourceRead:  # noqa: ANN001
    return SourceRead.model_validate(s).model_copy(update={
        "title": s.document.title, "filename": s.document.filename,
        "content_type": s.document.content_type, "policy_name": s.policy.name,
        "version": v.number, "state": v.state, "in_effect": v.state == svc.CURRENT,
        "replaced_on": v.replaced_on,
    })


def _read(db, sources) -> list[SourceRead]:  # noqa: ANN001
    if not sources:
        return []
    versions = svc.versions_of(db, sources[0].organisation_id, {s.policy_id for s in sources})
    found = {v.source.id: v for vs in versions.values() for v in vs}
    return [_one(s, found[s.id]) for s in sources]


def _policy(db, policy) -> PolicyRead:  # noqa: ANN001
    versions = svc.versions_of(db, policy.organisation_id, {policy.id})[policy.id]
    return PolicyRead(id=policy.id, name=policy.name,
                      versions=[_one(v.source, v) for v in versions])


@router.get("/summary", response_model=LibrarySummary)
def summary(request: Request, principal: Principal = Manager):
    return svc.summary(request.state.db, principal.actor)


@router.get("/search", response_model=SearchResults)
def search(request: Request, q: str = Query(min_length=2, max_length=500),
           limit: int = Query(default=8, ge=1, le=20), principal: Principal = Reader):
    results = svc.search(request.state.db, principal.actor.organisation_id, q, limit=limit)
    return SearchResults(query=q, mode=results.mode, note=results.note,
                         hits=[SearchHit(**{k: v for k, v in asdict(h).items()
                                            if k != "chunk_id"}) for h in results.hits])


@router.get("/policies", response_model=list[PolicyRead])
def list_policies(request: Request, principal: Principal = Manager):
    return [PolicyRead(id=p.id, name=p.name, versions=[_one(v.source, v) for v in versions])
            for p, versions in svc.list_policies(request.state.db, principal.actor)]


@router.patch("/policies/{policy_id}", response_model=PolicyRead)
def rename_policy(policy_id: uuid.UUID, payload: PolicyInput, request: Request,
                  principal: Principal = Manager):
    db = request.state.db
    return _policy(db, svc.rename_policy(db, principal.actor, policy_id, payload.name))


@router.get("/sources", response_model=list[SourceRead])
def list_sources(request: Request, principal: Principal = Manager):
    db = request.state.db
    return _read(db, svc.list_sources(db, principal.actor))


@router.post("/sources", response_model=SourceRead, status_code=status.HTTP_201_CREATED)
def add_source(payload: SourceInput, request: Request, principal: Principal = Manager):
    db = request.state.db
    src = svc.add_source(db, principal.actor, document_id=payload.document_id,
                         effective_from=payload.effective_from, policy_id=payload.policy_id,
                         policy_name=payload.policy_name)
    return _read(db, [src])[0]


@router.put("/sources/{source_id}", response_model=SourceRead)
def set_effective_from(source_id: uuid.UUID, payload: EffectiveInput, request: Request,
                       principal: Principal = Manager):
    db = request.state.db
    return _read(db, [svc.set_effective_from(db, principal.actor, source_id,
                                             payload.effective_from)])[0]


@router.post("/sources/{source_id}/move", response_model=SourceRead)
def move(source_id: uuid.UUID, payload: MoveInput, request: Request,
         principal: Principal = Manager):
    db = request.state.db
    return _read(db, [svc.move_source(db, principal.actor, source_id,
                                      policy_id=payload.policy_id, name=payload.name)])[0]


@router.post("/sources/{source_id}/reindex", response_model=SourceRead)
def reindex(source_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    return _read(db, [svc.reindex(db, principal.actor, source_id)])[0]


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove(source_id: uuid.UUID, request: Request, principal: Principal = Manager):
    svc.remove(request.state.db, principal.actor, source_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
