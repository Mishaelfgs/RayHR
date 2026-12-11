"""Turning an action the model asked for into a proposal, a suggestion or (for low-risk
actions under controlled autonomy) a change made at once; and confirming or dismissing
proposals later."""

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.agents.actions import ACTIONS, ActionDef, check_permission
from app.agents.context import AgentContext
from app.core.errors import BusinessRuleError, DomainError, NotFoundError
from app.models import AgentAction
from app.models.enums import ActionRisk, ActorType, AgentActionStatus, AutonomyLevel
from app.services import audit
from app.services.audit import Actor

PROPOSAL_TTL_DAYS = 7


def assistant_actor(actor: Actor) -> Actor:
    """The person, labelled as acting through the assistant (for changes made without a
    confirmation click)."""
    return Actor(type=ActorType.USER, id=actor.id, organisation_id=actor.organisation_id,
                 label=f"{actor.label} (via RayHR Assistant)", ip_address=actor.ip_address,
                 request_id=actor.request_id)


def propose(ctx: AgentContext, key: str, params: dict) -> dict:
    """Called by the proposal tools. Returns what the model is told."""
    spec = ACTIONS[key]
    check_permission(spec, ctx.permissions)
    prepared = spec.prepare(ctx.db, ctx.actor, ctx.permissions, params)
    auto = (ctx.level == AutonomyLevel.CONTROLLED_AUTONOMY and spec.risk == ActionRisk.LOW)
    status = (AgentActionStatus.SUGGESTED if ctx.level == AutonomyLevel.RECOMMEND
              else AgentActionStatus.PROPOSED)
    action = AgentAction(
        organisation_id=ctx.org_id, run_id=ctx.run_id, user_id=ctx.user.id, action=key,
        risk=spec.risk, status=status, title=prepared.title, details=prepared.details,
        params=prepared.params)
    ctx.db.add(action)
    ctx.db.commit()  # kept even if carrying it out fails below
    if auto:
        _execute(ctx.db, assistant_actor(ctx.actor), ctx.permissions, action, spec,
                 mode="automatic")
        if action.status == AgentActionStatus.EXECUTED:
            told = ("Done. This low-risk change was made at once under the organisation's "
                    "controlled-autonomy setting.")
        else:
            told = f"It could not be done: {action.error}"
    elif status == AgentActionStatus.SUGGESTED:
        told = ("Shown to the person as a suggestion with a link; they make the change "
                f"themselves on the {spec.label} screen. Nothing has been changed.")
    else:
        told = ("Shown to the person as a card with Confirm and Dismiss buttons. Nothing has "
                "changed yet: do not say it is done. Ask them to check the card and confirm.")
    return {"action_id": str(action.id), "status": action.status.value,
            "title": action.title, "details": action.details, "next": told,
            "_summary": f"{action.status.value.capitalize()}: {action.title}"}


def _execute(db: Session, actor: Actor, perms: frozenset[str], action: AgentAction,
             spec: ActionDef, *, mode: str) -> None:
    action_id = action.id
    try:
        check_permission(spec, perms)
        result = spec.execute(db, actor, perms, action.params)  # services commit
    except DomainError as exc:
        db.rollback()
        action = db.get(AgentAction, action_id)
        action.status = AgentActionStatus.FAILED
        action.error = exc.message
        action.decided_at = datetime.now(UTC)
        audit.record(db, actor, action="agent.action_failed", category="agents",
                     entity_type="agent_action", entity_id=action_id,
                     summary=f"Assistant action failed: {action.title}",
                     details={"action": action.action, "mode": mode, "error": exc.message})
        db.commit()
        return
    action = db.get(AgentAction, action_id)
    action.status = AgentActionStatus.EXECUTED
    action.result = result
    action.decided_at = datetime.now(UTC)
    audit.record(db, actor, action="agent.action_executed", category="agents",
                 entity_type="agent_action", entity_id=action_id,
                 summary=f"Assistant action carried out ({mode}): {action.title}",
                 details={"action": action.action, "mode": mode, "risk": action.risk.value,
                          "result": result})
    db.commit()


def _own_action(db: Session, actor: Actor, action_id) -> AgentAction:
    action = db.get(AgentAction, action_id)
    if not action or action.user_id != actor.id or action.organisation_id != actor.organisation_id:
        raise NotFoundError("Action not found")
    return action


def confirm(db: Session, actor: Actor, perms: frozenset[str], action_id) -> AgentAction:
    action = _own_action(db, actor, action_id)
    if action.status != AgentActionStatus.PROPOSED:
        raise BusinessRuleError("This action is no longer waiting for confirmation")
    if (datetime.now(UTC) - action.created_at).days >= PROPOSAL_TTL_DAYS:
        raise BusinessRuleError(f"Proposals expire after {PROPOSAL_TTL_DAYS} days; ask again")
    _execute(db, actor, perms, action, ACTIONS[action.action], mode="confirmed")
    return _own_action(db, actor, action_id)


def dismiss(db: Session, actor: Actor, action_id) -> AgentAction:
    action = _own_action(db, actor, action_id)
    if action.status not in (AgentActionStatus.PROPOSED, AgentActionStatus.SUGGESTED):
        raise BusinessRuleError("Only open proposals can be dismissed")
    action.status = AgentActionStatus.DISMISSED
    action.decided_at = datetime.now(UTC)
    db.commit()
    return action
