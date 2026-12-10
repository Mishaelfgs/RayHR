import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select

from app.api.deps import Principal, get_principal, require
from app.approvals import service as approvals
from app.models import AuditEvent
from app.models.enums import ApprovalStatus
from app.schemas.common import Page
from app.schemas.governance import (
    ApprovalDecision,
    ApprovalRead,
    AuditEventRead,
    NotificationList,
    NotificationRead,
)
from app.services import notifications

approvals_router = APIRouter(prefix="/approvals", tags=["approvals"])
activity_router = APIRouter(prefix="/activity", tags=["activity"])
notifications_router = APIRouter(prefix="/notifications", tags=["notifications"])


def _approval_out(a, principal: Principal) -> ApprovalRead:
    return ApprovalRead.model_validate(a).model_copy(update={
        "can_decide": approvals.can_decide(a, principal.user.id, principal.permissions)})


@approvals_router.get("", response_model=Page[ApprovalRead])
def list_approvals(
    request: Request,
    status_: ApprovalStatus | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
    principal: Principal = Depends(require("approvals.read")),
) -> Page[ApprovalRead]:
    items, total = approvals.list_approvals(request.state.db, principal.organisation_id,
                                            status=status_, page=page, page_size=page_size)
    return Page(items=[_approval_out(a, principal) for a in items], total=total, page=page,
                page_size=page_size)


@approvals_router.post("/{approval_id}/decision", response_model=ApprovalRead)
def decide_approval(
    approval_id: uuid.UUID, payload: ApprovalDecision, request: Request,
    principal: Principal = Depends(require("approvals.read")),
) -> ApprovalRead:
    a = approvals.decide(request.state.db, principal.actor, principal.permissions, approval_id,
                         payload.decision, payload.note)
    return _approval_out(a, principal)


@activity_router.get("", response_model=list[AuditEventRead])
def recent_activity(
    request: Request, category: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=20, ge=1, le=100),
    principal: Principal = Depends(require("audit.read")),
) -> list[AuditEventRead]:
    stmt = select(AuditEvent).where(AuditEvent.organisation_id == principal.organisation_id)
    if category:
        stmt = stmt.where(AuditEvent.category == category)
    stmt = stmt.order_by(AuditEvent.occurred_at.desc()).limit(limit)
    return [AuditEventRead.model_validate(e) for e in request.state.db.scalars(stmt)]


@notifications_router.get("", response_model=NotificationList)
def my_notifications(request: Request,
                     principal: Principal = Depends(get_principal)) -> NotificationList:
    items, unread = notifications.list_for_user(request.state.db, principal.user.id)
    return NotificationList(items=[NotificationRead.model_validate(n) for n in items],
                            unread_count=unread)


@notifications_router.post("/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def read_notification(notification_id: uuid.UUID, request: Request,
                      principal: Principal = Depends(get_principal)) -> None:
    notifications.mark_read(request.state.db, principal.user.id, notification_id)


@notifications_router.post("/read-all", status_code=status.HTTP_204_NO_CONTENT)
def read_all_notifications(request: Request,
                           principal: Principal = Depends(get_principal)) -> None:
    notifications.mark_all_read(request.state.db, principal.user.id)
