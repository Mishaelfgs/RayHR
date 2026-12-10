"""Human approval gates.

Workflows (Phase 4) and agents (Phase 5) create approvals through ``create_approval``;
only authorised humans decide them through ``decide``. Nothing in this module can
approve on someone's behalf.
"""

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleError, NotFoundError, PermissionDeniedError
from app.core.permissions import SENSITIVE_RISK_LEVELS
from app.models import Approval
from app.models.enums import ActorType, ApprovalStatus, NotificationSeverity, RiskLevel
from app.services import audit, notifications
from app.services.audit import Actor


def required_permissions(approval: Approval) -> set[str]:
    perms = {approval.required_permission}
    if approval.risk_level.value in SENSITIVE_RISK_LEVELS:
        perms.add("approvals.decide_sensitive")
    return perms


def can_decide(approval: Approval, user_id: uuid.UUID, permissions: frozenset[str]) -> bool:
    return (
        approval.status == ApprovalStatus.PENDING
        and approval.requested_by_user_id != user_id  # separation of duties
        and required_permissions(approval) <= permissions
    )


def create_approval(
    db: Session, actor: Actor, *, approval_type: str, title: str, risk_level: RiskLevel,
    description: str | None = None, subject_type: str | None = None,
    subject_id: uuid.UUID | None = None, payload: dict[str, Any] | None = None,
    required_permission: str = "approvals.decide", due_at: datetime | None = None,
) -> Approval:
    approval = Approval(
        organisation_id=actor.organisation_id, approval_type=approval_type, title=title,
        description=description, risk_level=risk_level, required_permission=required_permission,
        requested_by_type=actor.type,
        requested_by_user_id=actor.id if actor.type == ActorType.USER else None,
        subject_type=subject_type, subject_id=subject_id, payload=payload or {}, due_at=due_at,
    )
    db.add(approval)
    db.flush()
    audit.record(db, actor, action="approval.requested", category="approvals",
                 entity_type="approval", entity_id=approval.id,
                 summary=f"Requested approval: {title}",
                 details={"type": approval_type, "risk": risk_level.value})
    return approval


def list_approvals(
    db: Session, org_id: uuid.UUID, *, status: ApprovalStatus | None, page: int, page_size: int,
) -> tuple[list[Approval], int]:
    stmt = select(Approval).where(Approval.organisation_id == org_id)
    if status:
        stmt = stmt.where(Approval.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    stmt = stmt.order_by(Approval.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    return list(db.scalars(stmt).unique()), total


def decide(
    db: Session, actor: Actor, permissions: frozenset[str], approval_id: uuid.UUID,
    decision: Literal["approve", "reject"], note: str | None,
) -> Approval:
    approval = db.scalar(
        select(Approval)
        .where(Approval.id == approval_id, Approval.organisation_id == actor.organisation_id)
        .with_for_update(of=Approval)
    )
    if not approval:
        raise NotFoundError("Approval not found")
    if approval.status != ApprovalStatus.PENDING:
        raise BusinessRuleError(f"Approval is already {approval.status.value}")
    if actor.type != ActorType.USER:
        raise PermissionDeniedError("Only people can decide approvals")
    if approval.requested_by_user_id == actor.id:
        raise PermissionDeniedError("You cannot decide your own request")
    missing = required_permissions(approval) - permissions
    if missing:
        raise PermissionDeniedError(f"Missing permission: {', '.join(sorted(missing))}")
    if decision == "reject" and not (note and note.strip()):
        raise BusinessRuleError("A reason is required when rejecting")

    approval.status = ApprovalStatus.APPROVED if decision == "approve" else ApprovalStatus.REJECTED
    approval.decided_by_user_id = actor.id
    approval.decided_at = datetime.now(UTC)
    approval.decision_note = note.strip() if note else None
    verb = "Approved" if decision == "approve" else "Rejected"
    audit.record(db, actor, action=f"approval.{approval.status.value}", category="approvals",
                 entity_type="approval", entity_id=approval.id,
                 summary=f"{verb}: {approval.title}",
                 details={"risk": approval.risk_level.value, "note": approval.decision_note})
    if approval.requested_by_user_id:
        notifications.notify(
            db, organisation_id=actor.organisation_id, user_id=approval.requested_by_user_id,
            category="approval", title=f"{verb}: {approval.title}",
            body=f"{actor.label} {verb.lower()} your request."
            + (f" Note: {approval.decision_note}" if approval.decision_note else ""),
            severity=NotificationSeverity.SUCCESS if decision == "approve"
            else NotificationSeverity.WARNING,
            link="/command-centre#approvals",
        )
    db.commit()
    db.refresh(approval)
    return approval
