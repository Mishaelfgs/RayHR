import uuid

from fastapi import APIRouter, Depends, Query, Request

from app.agents import proposals, registry
from app.agents.actions import ACTIONS
from app.api.deps import Principal, get_principal, require, require_any
from app.core.permissions import ROLE_TEMPLATES
from app.models.enums import AgentRunStatus, AutonomyLevel
from app.schemas.agents import (
    ActionRead,
    AgentCatalogue,
    AgentStatus,
    AgentSummary,
    AskInput,
    ConversationDetail,
    ConversationRead,
    OversightRun,
    PolicyInput,
    PolicyRead,
    RunRead,
)
from app.schemas.common import Page
from app.services import agents as svc

router = APIRouter(prefix="/agents", tags=["agents"])
User = Depends(require("agents.use"))
Overseer = Depends(require("agents.manage"))

LEVEL_INFO = {
    AutonomyLevel.ASSIST: ("Assist", "Answers questions from RayHR data. Prepares nothing."),
    AutonomyLevel.RECOMMEND: ("Recommend", "Also suggests changes, which people make "
                                           "themselves on the usual screens."),
    AutonomyLevel.EXECUTE_WITH_APPROVAL: ("Execute with approval",
                                          "Also prepares changes that run only when the "
                                          "person confirms them."),
    AutonomyLevel.CONTROLLED_AUTONOMY: ("Controlled autonomy",
                                        "Low-risk changes to the person's own records run at "
                                        "once; everything else still needs confirming."),
}


def _action(a) -> ActionRead:
    return ActionRead.model_validate(a).model_copy(update={"href": ACTIONS[a.action].href})


def _run(r) -> RunRead:
    return RunRead.model_validate(r).model_copy(
        update={"actions": [_action(a) for a in r.actions]})


@router.get("/status", response_model=AgentStatus)
def get_status(request: Request, principal: Principal = Depends(get_principal)):
    return svc.status(request.state.db, principal.user, principal.permissions)


@router.get("/catalogue", response_model=AgentCatalogue)
def get_catalogue(principal: Principal = Depends(require_any("agents.use", "agents.manage"))):
    return AgentCatalogue(
        levels=[{"key": k.value, "label": v[0], "description": v[1]}
                for k, v in LEVEL_INFO.items()],
        roles=[{"key": k, "label": t["name"]} for k, t in ROLE_TEMPLATES.items()],
        specialists=[{"key": k, "label": label, "description": what}
                     for k, (label, what) in registry.SPECIALISTS.items()],
        actions=svc.action_catalogue(),
    )


@router.post("/ask", response_model=RunRead)
def ask(payload: AskInput, request: Request, principal: Principal = User):
    run = svc.ask(request.state.db, principal.user, principal.actor, principal.permissions,
                  payload.instruction, payload.conversation_id)
    return _run(run)


@router.get("/conversations", response_model=list[ConversationRead])
def list_conversations(request: Request, principal: Principal = User):
    return svc.list_conversations(request.state.db, principal.user)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: uuid.UUID, request: Request, principal: Principal = User):
    conv, runs = svc.get_conversation(request.state.db, principal.user, conversation_id)
    return ConversationDetail(**ConversationRead.model_validate(conv).model_dump(),
                              runs=[_run(r) for r in runs])


@router.post("/actions/{action_id}/confirm", response_model=ActionRead)
def confirm_action(action_id: uuid.UUID, request: Request, principal: Principal = User):
    return _action(proposals.confirm(request.state.db, principal.actor, principal.permissions,
                                     action_id))


@router.post("/actions/{action_id}/dismiss", response_model=ActionRead)
def dismiss_action(action_id: uuid.UUID, request: Request, principal: Principal = User):
    return _action(proposals.dismiss(request.state.db, principal.actor, action_id))


@router.get("/policy", response_model=PolicyRead)
def get_policy(request: Request,
               principal: Principal = Depends(require_any("agents.use", "agents.manage"))):
    return svc.get_policy(request.state.db, principal.organisation_id).__dict__


@router.put("/policy", response_model=PolicyRead)
def put_policy(payload: PolicyInput, request: Request, principal: Principal = Overseer):
    return svc.update_policy(request.state.db, principal.actor, enabled=payload.enabled,
                             default_level=payload.default_level,
                             role_levels=payload.role_levels,
                             daily_run_limit=payload.daily_run_limit).__dict__


@router.get("/summary", response_model=AgentSummary)
def get_summary(request: Request, principal: Principal = Overseer):
    return svc.summary(request.state.db, principal.organisation_id)


@router.get("/runs", response_model=Page[OversightRun])
def list_runs(request: Request, principal: Principal = Overseer,
              status: AgentRunStatus | None = None, user_id: uuid.UUID | None = None,
              page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
    rows, total = svc.list_runs(request.state.db, principal.organisation_id, user_id=user_id,
                                status=status, page=page, page_size=page_size)
    items = [OversightRun(
        id=r.id, user_name=r.user.full_name if r.user else None, status=r.status,
        autonomy_level=r.autonomy_level, agents=r.agents, model=r.model,
        input_tokens=r.input_tokens, output_tokens=r.output_tokens, started_at=r.started_at,
        finished_at=r.finished_at, error=r.error,
        steps=[s for s in r.steps], actions=[a for a in r.actions]) for r in rows]
    return Page(items=items, total=total, page=page, page_size=page_size)
