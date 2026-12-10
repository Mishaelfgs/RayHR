"""Audit trail writer. All important actions go through ``record``."""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditEvent
from app.models.enums import ActorType


@dataclass(frozen=True)
class Actor:
    type: ActorType
    id: uuid.UUID | None
    label: str
    organisation_id: uuid.UUID
    ip_address: str | None = None
    request_id: str | None = None

    @classmethod
    def system(cls, organisation_id: uuid.UUID, label: str = "RayHR System") -> "Actor":
        return cls(type=ActorType.SYSTEM, id=None, label=label, organisation_id=organisation_id)


def record(
    db: Session,
    actor: Actor,
    *,
    action: str,
    category: str,
    summary: str,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    details: dict[str, Any] | None = None,
) -> AuditEvent:
    event = AuditEvent(
        organisation_id=actor.organisation_id,
        actor_type=actor.type,
        actor_id=actor.id,
        actor_label=actor.label,
        action=action,
        category=category,
        summary=summary,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details or {},
        ip_address=actor.ip_address,
        request_id=actor.request_id,
    )
    db.add(event)
    return event
