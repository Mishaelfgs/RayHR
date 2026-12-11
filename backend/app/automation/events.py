"""Emitting domain events for workflows (the transactional outbox).

Services call ``emit`` inside the transaction that makes the change, so an event exists
if and only if the change was committed. Nothing is written when no active workflow
listens for the event.
"""

import uuid

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.automation.catalogue import EVENTS, employee_context
from app.models import Employee, Workflow, WorkflowEvent
from app.models.enums import WorkflowTrigger
from app.services.audit import Actor


def emit(db: Session, actor: Actor, event_type: str, *, employee: Employee | None = None,
         subject_type: str | None = None, subject_id: uuid.UUID | None = None,
         extra: dict[str, str | None] | None = None) -> WorkflowEvent | None:
    if event_type not in EVENTS:
        raise ValueError(f"Unknown workflow event: {event_type}")
    listening = db.scalar(select(exists().where(
        Workflow.organisation_id == actor.organisation_id, Workflow.is_active,
        Workflow.trigger_type == WorkflowTrigger.EVENT, Workflow.trigger_event == event_type)))
    if not listening:
        return None
    context: dict[str, str | None] = employee_context(employee) if employee else {}
    context |= extra or {}
    ev = WorkflowEvent(
        organisation_id=actor.organisation_id, event_type=event_type,
        subject_type=subject_type or ("employee" if employee else None),
        subject_id=subject_id or (employee.id if employee else None),
        context=context, actor_label=actor.label[:200],
    )
    db.add(ev)
    return ev
