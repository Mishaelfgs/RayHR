"""The AI assistant: policy, turns, conversations and oversight.

A turn is recorded before the model is called and finished afterwards, so failures leave
a trace. The person sees their own conversations. People with ``agents.manage`` see every
run for oversight (who, when, which tools and actions, outcome) but not what was said.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import openai
from agents import MaxTurnsExceeded, OutputGuardrailTripwireTriggered
from agents.exceptions import AgentsException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import registry, runtime
from app.agents.actions import ACTIONS
from app.agents.context import AgentContext
from app.core import metrics
from app.core.errors import (
    BusinessRuleError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitedError,
    ServiceUnavailableError,
)
from app.core.permissions import ROLE_TEMPLATES
from app.core.rate_limit import SlidingWindowLimiter
from app.models import (
    AgentAction,
    AgentConversation,
    AgentPolicy,
    AgentRun,
    AnalyticsBriefing,
    ScreeningSummary,
    User,
)
from app.models.enums import (
    AgentActionStatus,
    AgentRunStatus,
    AgentStepKind,
    AgentStepStatus,
    AutonomyLevel,
)
from app.services import audit
from app.services.audit import Actor
from app.services.lifecycle import org_today

log = logging.getLogger(__name__)

LEVEL_ORDER = list(AutonomyLevel)
MAX_ITEMS = 60  # model input items kept for follow-ups
PER_MINUTE = 6
_minute_limiter = SlidingWindowLimiter(PER_MINUTE, 60, name="ai")


# --- Policy -------------------------------------------------------------------------------

@dataclass
class PolicyView:
    enabled: bool
    default_level: AutonomyLevel
    role_levels: dict[str, AutonomyLevel]
    daily_run_limit: int
    updated_at: datetime | None
    updated_by: str | None


def get_policy(db: Session, org_id: uuid.UUID) -> PolicyView:
    p = db.scalar(select(AgentPolicy).where(AgentPolicy.organisation_id == org_id))
    if p is None:
        return PolicyView(True, AutonomyLevel.EXECUTE_WITH_APPROVAL, {}, 50, None, None)
    return PolicyView(p.enabled, p.default_level,
                      {k: AutonomyLevel(v) for k, v in (p.role_levels or {}).items()},
                      p.daily_run_limit, p.updated_at,
                      p.updated_by.full_name if p.updated_by else None)


def level_for(policy: PolicyView, user: User) -> AutonomyLevel:
    levels = [policy.role_levels.get(r.key, policy.default_level) for r in user.roles]
    return max(levels or [policy.default_level], key=LEVEL_ORDER.index)


def update_policy(db: Session, actor: Actor, *, enabled: bool, default_level: AutonomyLevel,
                  role_levels: dict[str, AutonomyLevel], daily_run_limit: int) -> PolicyView:
    unknown = set(role_levels) - set(ROLE_TEMPLATES)
    if unknown:
        raise BusinessRuleError(f"Unknown role(s): {', '.join(sorted(unknown))}")
    before = get_policy(db, actor.organisation_id)
    p = db.scalar(select(AgentPolicy).where(AgentPolicy.organisation_id == actor.organisation_id))
    if p is None:
        p = AgentPolicy(organisation_id=actor.organisation_id)
        db.add(p)
    p.enabled = enabled
    p.default_level = default_level
    p.role_levels = {k: v.value for k, v in sorted(role_levels.items())}
    p.daily_run_limit = daily_run_limit
    p.updated_by_user_id = actor.id
    audit.record(db, actor, action="agents.policy_updated", category="agents",
                 entity_type="agent_policy", entity_id=None,
                 summary="Changed the AI assistant settings",
                 details={"before": {"enabled": before.enabled,
                                     "default_level": before.default_level.value,
                                     "role_levels": {k: v.value for k, v in
                                                     before.role_levels.items()},
                                     "daily_run_limit": before.daily_run_limit},
                          "after": {"enabled": enabled, "default_level": default_level.value,
                                    "role_levels": p.role_levels,
                                    "daily_run_limit": daily_run_limit}})
    db.commit()
    return get_policy(db, actor.organisation_id)


# --- Usage --------------------------------------------------------------------------------

def used_today(db: Session, user_id: uuid.UUID) -> int:
    """AI requests in the last 24 hours: assistant turns, screening summaries and workforce
    briefings share the organisation's daily limit."""
    since = datetime.now(UTC) - timedelta(days=1)
    runs = db.scalar(select(func.count()).select_from(AgentRun).where(
        AgentRun.user_id == user_id, AgentRun.started_at >= since)) or 0
    screenings = db.scalar(select(func.count()).select_from(ScreeningSummary).where(
        ScreeningSummary.requested_by_user_id == user_id,
        ScreeningSummary.created_at >= since)) or 0
    briefings = db.scalar(select(func.count()).select_from(AnalyticsBriefing).where(
        AnalyticsBriefing.requested_by_user_id == user_id,
        AnalyticsBriefing.created_at >= since)) or 0
    return runs + screenings + briefings


def check_available(db: Session, user: User, what: str) -> PolicyView:
    """Shared gate for every AI feature: configured, switched on, within limits."""
    if not runtime.configured():
        reason = runtime.not_configured_reason().removeprefix("The AI isn't set up: ")
        raise ServiceUnavailableError(f"{what} isn't available: {reason}", code="ai_unavailable")
    policy = get_policy(db, user.organisation_id)
    if not policy.enabled:
        raise PermissionDeniedError("AI features are switched off for your organisation")
    if used_today(db, user.id) >= policy.daily_run_limit:
        raise BusinessRuleError(f"You've reached your organisation's limit of "
                                f"{policy.daily_run_limit} AI requests in 24 hours")
    decision = _minute_limiter.hit(str(user.id))
    if not decision:
        raise RateLimitedError("Too many AI requests in a minute; wait a moment and try again",
                               retry_after=decision.retry_after)
    return policy


def failure_message(exc: Exception, ref: uuid.UUID) -> str:
    """A plain explanation of why a model call failed; details go to the log only."""
    if isinstance(exc, MaxTurnsExceeded):
        return ("The assistant took too many steps without an answer. Try a simpler or more "
                "specific request.")
    if isinstance(exc, (openai.APIConnectionError, openai.APITimeoutError)):
        return "The AI provider couldn't be reached. Try again shortly."
    if isinstance(exc, openai.APIStatusError):
        log.warning("AI provider error %s on %s", exc.status_code, ref)
        return f"The AI provider returned an error ({exc.status_code})."
    if isinstance(exc, AgentsException):
        log.warning("AI request %s failed: %s", ref, exc)
        return "The AI couldn't complete this request."
    log.exception("AI request %s failed unexpectedly", ref, exc_info=exc)
    return "Something went wrong in RayHR. It has been logged; please try again."


# --- Status -------------------------------------------------------------------------------

def status(db: Session, user: User, permissions: frozenset[str]) -> dict:
    policy = get_policy(db, user.organisation_id)
    used = used_today(db, user.id)
    return {
        "configured": runtime.configured(), "enabled": policy.enabled,
        "can_use": "agents.use" in permissions, "level": level_for(policy, user),
        "model": runtime.model_name() if runtime.configured() else None,
        "provider": runtime.provider() if runtime.configured() else None,
        "runs_today": used, "daily_run_limit": policy.daily_run_limit,
    }


# --- Turns --------------------------------------------------------------------------------

def _title(instruction: str) -> str:
    line = " ".join(instruction.split())
    return line if len(line) <= 80 else line[:79].rstrip() + "…"


def ask(db: Session, user: User, actor: Actor, permissions: frozenset[str],
        instruction: str, conversation_id: uuid.UUID | None) -> AgentRun:
    instruction = instruction.strip()
    if not instruction:
        raise BusinessRuleError("Type a question or instruction")
    policy = check_available(db, user, "The AI assistant")

    if conversation_id:
        conv = _own_conversation(db, user, conversation_id)
    else:
        conv = AgentConversation(organisation_id=actor.organisation_id, user_id=user.id,
                                 title=_title(instruction), items=[])
        db.add(conv)
    level = level_for(policy, user)
    db.flush()
    run = AgentRun(organisation_id=actor.organisation_id, conversation_id=conv.id,
                   user_id=user.id, instruction=instruction, status=AgentRunStatus.RUNNING,
                   autonomy_level=level, model=runtime.model_name())
    db.add(run)
    conv.updated_at = datetime.now(UTC)
    db.commit()

    ctx = AgentContext(db=db, user=user, actor=actor, permissions=permissions, level=level,
                       run_id=run.id, today=org_today(db, actor.organisation_id))
    # Passages found earlier in the conversation keep their refs, so the history stays
    # consistent and a new search never reuses a ref.
    for earlier in db.scalars(select(AgentRun.citations).where(
            AgentRun.conversation_id == conv.id, AgentRun.id != run.id)):
        for c in earlier or []:
            ctx.citations.setdefault(c["ref"], {k: v for k, v in c.items()
                                                if k not in ("ref", "cited")})
    items = list(conv.items or []) + [{"role": "user", "content": instruction}]
    try:
        result = runtime.run(ctx, conv.last_agent or registry.ASSISTANT, items)
    except OutputGuardrailTripwireTriggered as exc:
        db.rollback()
        name = exc.guardrail_result.guardrail.get_name()
        summary, answer = BLOCKED.get(name, BLOCKED["no_secrets"])
        ctx.record(AgentStepKind.GUARDRAIL, name, AgentStepStatus.DENIED, summary=summary)
        return _finish(db, run, ctx, AgentRunStatus.BLOCKED, answer=answer)
    except Exception as exc:
        db.rollback()
        return _finish(db, run, ctx, AgentRunStatus.FAILED, error=failure_message(exc, run.id))

    usage = result.context_wrapper.usage
    conv = db.get(AgentConversation, conv.id)
    conv.items = result.to_input_list()[-MAX_ITEMS:]
    conv.last_agent = result.last_agent.name
    return _finish(db, run, ctx, AgentRunStatus.COMPLETED, answer=str(result.final_output),
                   input_tokens=usage.input_tokens, output_tokens=usage.output_tokens)


BLOCKED = {  # output guardrail name -> (step summary, what the person is told)
    "no_secrets": ("The answer looked like it contained a credential and was withheld",
                   "I can't show that answer: it looked like it contained a password or key. "
                   "Please ask in a different way."),
    "cited_sources": ("The answer cited policy passages the search didn't return and was "
                      "withheld",
                      "I can't show that answer: it cited policy text I couldn't check. "
                      "Please ask again."),
}


def _citations(ctx: AgentContext, answer: str | None) -> list[dict]:
    """The passages this run retrieved, and any earlier ones its answer cites, marked
    with whether the answer cites them (cited first, in order of use)."""
    cited = registry.cited_refs(answer or "") if answer else []
    refs = [r for r in cited if r in ctx.citations]
    refs += [r for r in ctx.retrieved if r not in refs]
    return [{"ref": r, "cited": r in cited, **ctx.citations[r]} for r in refs]


def _finish(db: Session, run: AgentRun, ctx: AgentContext, status: AgentRunStatus, *,
            answer: str | None = None, error: str | None = None, input_tokens: int = 0,
            output_tokens: int = 0) -> AgentRun:
    run = db.get(AgentRun, run.id)
    run.status = status
    run.answer = answer
    run.citations = _citations(ctx, answer if status == AgentRunStatus.COMPLETED else None)
    run.error = error
    run.agents = list(dict.fromkeys(ctx.agents_used))
    run.input_tokens = input_tokens
    run.output_tokens = output_tokens
    run.finished_at = datetime.now(UTC)
    db.commit()
    db.refresh(run)
    metrics.AI_RUNS.labels("assistant", status.value).inc()
    metrics.AI_TOKENS.labels("input").inc(input_tokens)
    metrics.AI_TOKENS.labels("output").inc(output_tokens)
    return run


# --- Conversations ------------------------------------------------------------------------

def _own_conversation(db: Session, user: User, conversation_id: uuid.UUID) -> AgentConversation:
    conv = db.get(AgentConversation, conversation_id)
    if not conv or conv.user_id != user.id:
        raise NotFoundError("Conversation not found")
    return conv


def list_conversations(db: Session, user: User) -> list[AgentConversation]:
    return list(db.scalars(select(AgentConversation).where(
        AgentConversation.user_id == user.id)
        .order_by(AgentConversation.updated_at.desc()).limit(50)))


def get_conversation(db: Session, user: User,
                     conversation_id: uuid.UUID) -> tuple[AgentConversation, list[AgentRun]]:
    conv = _own_conversation(db, user, conversation_id)
    runs = list(db.scalars(select(AgentRun).where(AgentRun.conversation_id == conv.id)
                           .order_by(AgentRun.started_at)))
    return conv, runs


# --- Oversight ----------------------------------------------------------------------------

def list_runs(db: Session, org_id: uuid.UUID, *, user_id: uuid.UUID | None,
              status: AgentRunStatus | None, page: int, page_size: int):
    stmt = select(AgentRun).where(AgentRun.organisation_id == org_id)
    if user_id:
        stmt = stmt.where(AgentRun.user_id == user_id)
    if status:
        stmt = stmt.where(AgentRun.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(db.scalars(stmt.order_by(AgentRun.started_at.desc())
                           .offset((page - 1) * page_size).limit(page_size)))
    return rows, total


def summary(db: Session, org_id: uuid.UUID) -> dict:
    week = datetime.now(UTC) - timedelta(days=7)

    def runs(*conds) -> int:  # noqa: ANN002
        return db.scalar(select(func.count()).select_from(AgentRun).where(
            AgentRun.organisation_id == org_id, AgentRun.started_at >= week, *conds)) or 0

    def acts(*conds) -> int:  # noqa: ANN002
        return db.scalar(select(func.count()).select_from(AgentAction).where(
            AgentAction.organisation_id == org_id, AgentAction.created_at >= week, *conds)) or 0

    def screenings(*conds) -> int:  # noqa: ANN002
        return db.scalar(select(func.count()).select_from(ScreeningSummary).where(
            ScreeningSummary.organisation_id == org_id, ScreeningSummary.created_at >= week,
            *conds)) or 0

    return {
        "configured": runtime.configured(),
        "enabled": get_policy(db, org_id).enabled,
        "runs_7d": runs(),
        "failed_7d": runs(AgentRun.status.in_((AgentRunStatus.FAILED, AgentRunStatus.BLOCKED))),
        "people_7d": db.scalar(select(func.count(func.distinct(AgentRun.user_id))).where(
            AgentRun.organisation_id == org_id, AgentRun.started_at >= week)) or 0,
        "actions_proposed_7d": acts(),
        "actions_executed_7d": acts(AgentAction.status == AgentActionStatus.EXECUTED),
        "screenings_7d": screenings(),
        "screenings_incomplete_7d": screenings(
            ScreeningSummary.status != AgentRunStatus.COMPLETED),
    }


def action_catalogue() -> list[dict]:
    return [{"key": a.key, "label": a.label, "risk": a.risk.value, "permission": a.permission}
            for a in ACTIONS.values()]
