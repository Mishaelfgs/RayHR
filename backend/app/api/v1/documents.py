import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status

from app.api.deps import Principal, require, require_any
from app.core.errors import BusinessRuleError
from app.models.enums import DocumentCategory, DocumentVisibility
from app.schemas.common import Page
from app.schemas.documents import (
    AckStatus,
    DeleteInput,
    DocumentRead,
    DocumentsSummary,
    GenerateInput,
    PlaceholderInfo,
    Preview,
    RenderInput,
    TemplateInput,
    TemplateRead,
)
from app.services import documents as svc
from app.services.files import MAX_BYTES, content_disposition

router = APIRouter(prefix="/documents", tags=["documents"])
Reader = Depends(require_any("documents.access", "documents.manage"))
Manager = Depends(require("documents.manage"))


def _docs(db, docs, p: Principal) -> list[DocumentRead]:
    extras = svc.document_extras(db, p.actor, p.permissions, docs)
    return [DocumentRead.model_validate(d).model_copy(update=extras[d.id]) for d in docs]


def _tpl(t) -> TemplateRead:
    return TemplateRead.model_validate(t).model_copy(
        update={"placeholders": svc.placeholders_in(t.body)})


@router.get("/summary", response_model=DocumentsSummary)
def summary(request: Request, principal: Principal = Reader):
    return svc.summary(request.state.db, principal.actor, principal.permissions)


# Templates (before /{document_id} so the paths don't collide) -----------------------------

@router.get("/templates/placeholders", response_model=list[PlaceholderInfo])
def placeholders(principal: Principal = Manager):
    return [PlaceholderInfo(key=k, description=v) for k, v in svc.PLACEHOLDERS.items()]


@router.get("/templates", response_model=list[TemplateRead])
def list_templates(request: Request, include_archived: bool = False,
                   principal: Principal = Manager):
    return [_tpl(t) for t in svc.list_templates(request.state.db, principal.actor,
                                                include_archived)]


@router.post("/templates", response_model=TemplateRead, status_code=status.HTTP_201_CREATED)
def create_template(payload: TemplateInput, request: Request, principal: Principal = Manager):
    return _tpl(svc.save_template(request.state.db, principal.actor, payload))


@router.put("/templates/{template_id}", response_model=TemplateRead)
def update_template(template_id: uuid.UUID, payload: TemplateInput, request: Request,
                    principal: Principal = Manager):
    return _tpl(svc.save_template(request.state.db, principal.actor, payload, template_id))


@router.post("/templates/{template_id}/archive", response_model=TemplateRead)
def archive_template(template_id: uuid.UUID, request: Request, principal: Principal = Manager):
    return _tpl(svc.set_template_active(request.state.db, principal.actor, template_id, False))


@router.post("/templates/{template_id}/restore", response_model=TemplateRead)
def restore_template(template_id: uuid.UUID, request: Request, principal: Principal = Manager):
    return _tpl(svc.set_template_active(request.state.db, principal.actor, template_id, True))


@router.post("/templates/{template_id}/preview", response_model=Preview)
def preview(template_id: uuid.UUID, payload: RenderInput, request: Request,
            principal: Principal = Manager):
    return svc.preview(request.state.db, principal.actor, template_id, payload.employee_id)


@router.post("/templates/{template_id}/generate", response_model=DocumentRead,
             status_code=status.HTTP_201_CREATED)
def generate(template_id: uuid.UUID, payload: GenerateInput, request: Request,
             principal: Principal = Manager):
    db = request.state.db
    doc = svc.generate(db, principal.actor, template_id, employee_id=payload.employee_id,
                       title=payload.title, visibility=payload.visibility,
                       requires_ack=payload.requires_acknowledgement)
    return _docs(db, [doc], principal)[0]


# Documents --------------------------------------------------------------------------------

@router.get("", response_model=Page[DocumentRead])
def list_documents(request: Request,
                   scope: Literal["mine", "company", "employee", "all"] = "mine",
                   employee_id: uuid.UUID | None = None,
                   category: DocumentCategory | None = None,
                   q: str | None = Query(default=None, max_length=100),
                   expiring: bool = False,
                   page: int = Query(default=1, ge=1),
                   page_size: int = Query(default=50, ge=1, le=100),
                   principal: Principal = Reader):
    db = request.state.db
    items, total = svc.list_documents(db, principal.actor, principal.permissions, scope=scope,
                                      employee_id=employee_id, category=category, q=q,
                                      expiring=expiring, page=page, page_size=page_size)
    return Page(items=_docs(db, items, principal), total=total, page=page, page_size=page_size)


@router.post("", response_model=DocumentRead, status_code=status.HTTP_201_CREATED)
async def upload(request: Request,
                 file: Annotated[UploadFile, File()],
                 title: Annotated[str, Form(max_length=200)],
                 category: Annotated[DocumentCategory, Form()],
                 visibility: Annotated[DocumentVisibility, Form()] = DocumentVisibility.SHARED,
                 employee_id: Annotated[uuid.UUID | None, Form()] = None,
                 description: Annotated[str | None, Form(max_length=2000)] = None,
                 requires_acknowledgement: Annotated[bool, Form()] = False,
                 expires_on: Annotated[date | None, Form()] = None,
                 principal: Principal = Reader):
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise BusinessRuleError("Files can be at most 10 MB")
    db = request.state.db
    doc = svc.upload(db, principal.actor, principal.permissions, filename=file.filename or "",
                     data=data, title=title, category=category, visibility=visibility,
                     employee_id=employee_id, description=description,
                     requires_ack=requires_acknowledgement, expires_on=expires_on)
    return _docs(db, [doc], principal)[0]


@router.get("/{document_id}", response_model=DocumentRead)
def get_document(document_id: uuid.UUID, request: Request, principal: Principal = Reader):
    db = request.state.db
    doc = svc.get_document(db, principal.actor, principal.permissions, document_id)
    return _docs(db, [doc], principal)[0]


@router.get("/{document_id}/download")
def download(document_id: uuid.UUID, request: Request, principal: Principal = Reader):
    doc, data = svc.download(request.state.db, principal.actor, principal.permissions,
                             document_id)
    return Response(content=data, media_type=doc.content_type, headers={
        "Content-Disposition": content_disposition(doc.filename),
        "Cache-Control": "private, no-store",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    })


@router.post("/{document_id}/delete", status_code=status.HTTP_204_NO_CONTENT)
def delete(document_id: uuid.UUID, payload: DeleteInput, request: Request,
           principal: Principal = Reader):
    svc.delete(request.state.db, principal.actor, principal.permissions, document_id,
               payload.reason)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{document_id}/acknowledge", response_model=DocumentRead)
def acknowledge(document_id: uuid.UUID, request: Request, principal: Principal = Reader):
    db = request.state.db
    doc = svc.acknowledge(db, principal.actor, principal.permissions, document_id)
    return _docs(db, [doc], principal)[0]


@router.get("/{document_id}/acknowledgements", response_model=AckStatus)
def acknowledgements(document_id: uuid.UUID, request: Request, principal: Principal = Manager):
    return svc.acknowledgement_status(request.state.db, principal.actor, principal.permissions,
                                      document_id)
