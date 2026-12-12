import uuid
from dataclasses import asdict

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import Principal, require, require_any
from app.schemas.knowledge import (
    EffectiveInput,
    LibrarySummary,
    SearchHit,
    SearchResults,
    SourceInput,
    SourceRead,
)
from app.services import knowledge as svc

router = APIRouter(prefix="/knowledge", tags=["knowledge"])
Reader = Depends(require_any("documents.access", "documents.manage"))
Manager = Depends(require("documents.manage"))


def _read(db, sources) -> list[SourceRead]:  # noqa: ANN001
    if not sources:
        return []
    today = svc.today(db, sources[0].organisation_id)
    return [SourceRead.model_validate(s).model_copy(update={
        "title": s.document.title, "filename": s.document.filename,
        "content_type": s.document.content_type,
        "in_effect": s.effective_from is None or s.effective_from <= today,
    }) for s in sources]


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


@router.get("/sources", response_model=list[SourceRead])
def list_sources(request: Request, principal: Principal = Manager):
    db = request.state.db
    return _read(db, svc.list_sources(db, principal.actor))


@router.post("/sources", response_model=SourceRead, status_code=status.HTTP_201_CREATED)
def add_source(payload: SourceInput, request: Request, principal: Principal = Manager):
    db = request.state.db
    src = svc.add_source(db, principal.actor, document_id=payload.document_id,
                         effective_from=payload.effective_from)
    return _read(db, [src])[0]


@router.put("/sources/{source_id}", response_model=SourceRead)
def set_effective_from(source_id: uuid.UUID, payload: EffectiveInput, request: Request,
                       principal: Principal = Manager):
    db = request.state.db
    return _read(db, [svc.set_effective_from(db, principal.actor, source_id,
                                             payload.effective_from)])[0]


@router.post("/sources/{source_id}/reindex", response_model=SourceRead)
def reindex(source_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    return _read(db, [svc.reindex(db, principal.actor, source_id)])[0]


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove(source_id: uuid.UUID, request: Request, principal: Principal = Manager):
    svc.remove(request.state.db, principal.actor, source_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
