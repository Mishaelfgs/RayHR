"""AI screening summaries for applications (advisory; a person screens).

Anyone who can see an application can read its summaries. Only people who run recruitment
(``recruitment.manage``) can ask for one, and only through a person's own session: the
summary never moves the application, and stage changes stay with ``recruitment.move``'s
human-only rules. Each request is recorded before the model is called, audited without its
content, and noted in the application's history so reviewers know one was produced.
"""

import uuid
from datetime import UTC, datetime

from agents import OutputGuardrailTripwireTriggered
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.agents import runtime
from app.agents import screening as sc
from app.core import metrics
from app.core.errors import BusinessRuleError, PermissionDeniedError
from app.models import (
    Application,
    ApplicationEvent,
    Organisation,
    ScreeningSummary,
    User,
)
from app.models.enums import ActorType, AgentRunStatus, ApplicationStage
from app.services import agents as agent_service
from app.services import audit
from app.services.audit import Actor
from app.services.recruitment import get_application

HISTORY = 5


def _notes(db: Session, app: Application) -> list[ApplicationEvent]:
    """Notes about the candidate: free notes and the note made when they applied. Stage
    decisions (e.g. a rejection reason) are left out so a summary can't echo a decision."""
    return list(db.scalars(
        select(ApplicationEvent)
        .where(ApplicationEvent.application_id == app.id,
               ApplicationEvent.note.is_not(None),
               or_(ApplicationEvent.kind == "note",
                   (ApplicationEvent.kind == "stage_change")
                   & (ApplicationEvent.from_stage.is_(None))
                   & (ApplicationEvent.to_stage == ApplicationStage.APPLIED.value)))
        .order_by(ApplicationEvent.recorded_at).limit(20)))


def _input(db: Session, app: Application) -> dict:
    return sc.build_input(app, _notes(db, app))


def overview(db: Session, actor: Actor, permissions: frozenset[str],
             app_id: uuid.UUID) -> dict:
    app = get_application(db, actor, permissions, app_id)
    policy = agent_service.get_policy(db, actor.organisation_id)
    items = list(db.scalars(select(ScreeningSummary)
                            .where(ScreeningSummary.application_id == app.id)
                            .order_by(ScreeningSummary.created_at.desc()).limit(HISTORY)))
    data = _input(db, app)
    current = sc.digest(data)
    return {
        "configured": runtime.configured(),
        "enabled": policy.enabled,
        "can_generate": "recruitment.manage" in permissions,
        "has_information": sc.has_candidate_information(data),
        "summaries": [read(s, current) for s in items],
    }


def read(row: ScreeningSummary, current_digest: str | None) -> dict:
    return {
        "id": row.id, "status": row.status.value, "content": row.content, "error": row.error,
        "model": row.model, "created_at": row.created_at, "finished_at": row.finished_at,
        "requested_by": row.requested_by.full_name if row.requested_by else None,
        "out_of_date": current_digest is not None and row.input_digest != current_digest,
    }


def generate(db: Session, user: User, actor: Actor, permissions: frozenset[str],
             app_id: uuid.UUID) -> ScreeningSummary:
    if actor.type != ActorType.USER:
        raise PermissionDeniedError("Screening summaries are asked for by a person")
    if "recruitment.manage" not in permissions:
        raise PermissionDeniedError("Only people who run recruitment can ask for a summary")
    app = get_application(db, actor, permissions, app_id)
    data = _input(db, app)
    if not sc.has_candidate_information(data):
        raise BusinessRuleError("There's nothing about the candidate to summarise yet. Add a "
                                "profile summary or a note first.")
    agent_service.check_available(db, user, "AI screening")

    row = ScreeningSummary(organisation_id=actor.organisation_id, application_id=app.id,
                           requested_by_user_id=user.id, status=AgentRunStatus.RUNNING,
                           input_digest=sc.digest(data), model=runtime.model_name())
    db.add(row)
    db.commit()
    row_id, org_name = row.id, db.scalar(select(Organisation.name).where(
        Organisation.id == actor.organisation_id))

    content, error, status, guardrail = None, None, AgentRunStatus.COMPLETED, None
    tokens = (0, 0)
    try:
        result = runtime.run_once(sc.agent(org_name or "the organisation"), sc.prompt(data),
                                  workflow="RayHR screening summary",
                                  guardrails=sc.GUARDRAILS, context=sc.guard_context(data))
        output = result.final_output_as(sc.ScreeningOutput, raise_if_incorrect_type=True)
        content = sc.clip(output)
        usage = result.context_wrapper.usage
        tokens = (usage.input_tokens, usage.output_tokens)
    except OutputGuardrailTripwireTriggered as exc:
        guardrail = exc.guardrail_result.guardrail.get_name()
        status = AgentRunStatus.BLOCKED
        why = sc.GUARDRAIL_TEXT.get(guardrail, "it broke a rule")
        error = (f"The summary was withheld because {why}. Screen this application "
                 "yourself, or try again.")
    except Exception as exc:  # noqa: BLE001 - every failure is recorded and explained
        status = AgentRunStatus.FAILED
        error = agent_service.failure_message(exc, row_id)
    db.rollback()

    row = db.get(ScreeningSummary, row_id)
    row.status, row.content, row.error = status, content, error
    row.input_tokens, row.output_tokens = tokens
    row.finished_at = datetime.now(UTC)
    app = db.get(Application, app_id)
    db.add(ApplicationEvent(
        organisation_id=app.organisation_id, application_id=app.id, kind="ai_summary",
        details={"summary_id": str(row.id), "status": status.value},
        recorded_by_label=actor.label, recorded_by_user_id=actor.id))
    audit.record(db, actor, action="application.ai_summary", category="recruitment",
                 entity_type="application", entity_id=app.id,
                 summary=f"AI screening summary {status.value} for {app.candidate.full_name} "
                         f"({app.vacancy.title})",
                 details={"summary_id": str(row.id), "status": status.value,
                          "guardrail": guardrail, "model": row.model})
    db.commit()
    db.refresh(row)
    metrics.AI_RUNS.labels("screening", status.value).inc()
    metrics.AI_TOKENS.labels("input").inc(tokens[0])
    metrics.AI_TOKENS.labels("output").inc(tokens[1])
    return row
