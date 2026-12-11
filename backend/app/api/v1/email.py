import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.api.deps import Principal, get_principal, require, require_any
from app.core.config import get_settings
from app.models import User
from app.models.enums import EmailStatus
from app.schemas.common import Page
from app.schemas.email import EmailMessageRead, EmailStatusRead
from app.services import email as svc

router = APIRouter(prefix="/email", tags=["email"])
Reader = Depends(require_any("workflows.read", "workflows.manage"))
Manager = Depends(require("workflows.manage"))

_DESCRIPTIONS = {
    "smtp": "Emails are sent through your organisation's mail server.",
    "log": "Development mode: emails are written to the worker log and not sent.",
    "not_configured": "Email delivery isn't set up, so notifications are shown in RayHR only.",
}


@router.get("/status", response_model=EmailStatusRead)
def email_status(principal: Principal = Depends(get_principal)):
    mode = get_settings().email_mode
    return EmailStatusRead(mode=mode, description=_DESCRIPTIONS[mode])


@router.get("/messages", response_model=Page[EmailMessageRead])
def list_messages(
    request: Request, status_: EmailStatus | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100),
    principal: Principal = Reader,
):
    items, total = svc.list_messages(request.state.db, principal.organisation_id,
                                     status=status_, q=q, page=page, page_size=page_size)
    return Page(items=[EmailMessageRead.model_validate(m) for m in items], total=total,
                page=page, page_size=page_size)


@router.post("/messages/{message_id}/retry", response_model=EmailMessageRead)
def retry_message(message_id: uuid.UUID, request: Request, principal: Principal = Manager):
    return svc.retry(request.state.db, principal.actor, message_id)


@router.post("/test", response_model=EmailMessageRead, status_code=status.HTTP_202_ACCEPTED)
def send_test(request: Request, principal: Principal = Depends(get_principal)):
    if not (principal.can("workflows.manage") or principal.can("organisation.manage")):
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            detail="Missing permission: one of workflows.manage, "
                                   "organisation.manage")
    db = request.state.db
    return svc.send_test(db, principal.actor, db.get(User, principal.user.id))
