import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.enums import ActorType, ApprovalStatus, RiskLevel
from app.schemas.common import ORMModel


class UserRef(ORMModel):
    id: uuid.UUID
    full_name: str


class ApprovalRead(ORMModel):
    id: uuid.UUID
    approval_type: str
    title: str
    description: str | None
    status: ApprovalStatus
    risk_level: RiskLevel
    required_permission: str
    requested_by_type: ActorType
    requested_by: UserRef | None
    assignee: UserRef | None
    subject_type: str | None
    subject_id: uuid.UUID | None
    payload: dict[str, Any]
    due_at: datetime | None
    decided_by: UserRef | None
    decided_at: datetime | None
    decision_note: str | None
    created_at: datetime
    can_decide: bool = False


class ApprovalDecision(BaseModel):
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=2000)


class AuditEventRead(ORMModel):
    id: uuid.UUID
    occurred_at: datetime
    actor_type: ActorType
    actor_label: str
    action: str
    category: str
    entity_type: str | None
    entity_id: uuid.UUID | None
    summary: str


class NotificationRead(ORMModel):
    id: uuid.UUID
    category: str
    severity: str
    title: str
    body: str | None
    link: str | None
    read_at: datetime | None
    created_at: datetime


class NotificationList(BaseModel):
    items: list[NotificationRead]
    unread_count: int
