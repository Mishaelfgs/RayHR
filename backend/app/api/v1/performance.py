import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.deps import Principal, require, require_any
from app.models.enums import GoalStatus, ReviewStatus
from app.schemas.common import Page
from app.schemas.performance import (
    AcknowledgeInput,
    CheckInCreate,
    CheckInRead,
    CycleCreate,
    CycleRead,
    CycleUpdate,
    GoalCreate,
    GoalRead,
    GoalUpdate,
    ManagerAssessmentInput,
    PerformanceSummary,
    ReasonInput,
    ReassignInput,
    ReviewEventRead,
    ReviewRead,
    SelfAssessmentInput,
    SyncResult,
)
from app.services import performance as svc

router = APIRouter(prefix="/performance", tags=["performance"])
Reader = Depends(require_any("performance.participate", "performance.manage"))
Manager = Depends(require("performance.manage"))


def _cycle(db, c, p: Principal) -> CycleRead:
    return CycleRead.model_validate(c).model_copy(update=svc.cycle_extras(db, c, p.permissions))


def _review(db, r, p: Principal, me=None) -> ReviewRead:
    return ReviewRead.model_validate(r).model_copy(
        update=svc.review_view(db, p.actor, p.permissions, r, me))


def _goal(db, g, p: Principal) -> GoalRead:
    return GoalRead.model_validate(g).model_copy(
        update=svc.goal_extras(db, p.actor, p.permissions, g))


@router.get("/summary", response_model=PerformanceSummary)
def summary(request: Request, principal: Principal = Reader):
    return svc.summary(request.state.db, principal.actor, principal.permissions)


# Cycles -----------------------------------------------------------------------------------

@router.get("/cycles", response_model=list[CycleRead])
def list_cycles(request: Request, principal: Principal = Reader):
    db = request.state.db
    return [_cycle(db, c, principal)
            for c in svc.list_cycles(db, principal.actor, principal.permissions)]


@router.post("/cycles", response_model=CycleRead, status_code=status.HTTP_201_CREATED)
def create_cycle(payload: CycleCreate, request: Request, principal: Principal = Manager):
    db = request.state.db
    return _cycle(db, svc.create_cycle(db, principal.actor, payload), principal)


@router.get("/cycles/{cycle_id}", response_model=CycleRead)
def get_cycle(cycle_id: uuid.UUID, request: Request, principal: Principal = Reader):
    db = request.state.db
    return _cycle(db, svc.get_cycle(db, principal.actor, principal.permissions, cycle_id),
                  principal)


@router.patch("/cycles/{cycle_id}", response_model=CycleRead)
def update_cycle(cycle_id: uuid.UUID, payload: CycleUpdate, request: Request,
                 principal: Principal = Manager):
    db = request.state.db
    return _cycle(db, svc.update_cycle(db, principal.actor, principal.permissions, cycle_id,
                                       payload), principal)


@router.post("/cycles/{cycle_id}/activate", response_model=SyncResult)
def activate_cycle(cycle_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    cycle, created = svc.activate_cycle(db, principal.actor, principal.permissions, cycle_id)
    return SyncResult(created=created, cycle=_cycle(db, cycle, principal))


@router.post("/cycles/{cycle_id}/sync", response_model=SyncResult)
def sync_cycle(cycle_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    cycle, created = svc.sync_cycle(db, principal.actor, principal.permissions, cycle_id)
    return SyncResult(created=created, cycle=_cycle(db, cycle, principal))


@router.post("/cycles/{cycle_id}/close", response_model=CycleRead)
def close_cycle(cycle_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    return _cycle(db, svc.close_cycle(db, principal.actor, principal.permissions, cycle_id),
                  principal)


# Reviews ----------------------------------------------------------------------------------

@router.get("/reviews", response_model=Page[ReviewRead])
def list_reviews(request: Request, scope: Literal["mine", "team", "all"] = "mine",
                 cycle_id: uuid.UUID | None = None,
                 status_: ReviewStatus | None = Query(default=None, alias="status"),
                 page: int = Query(default=1, ge=1),
                 page_size: int = Query(default=50, ge=1, le=100),
                 principal: Principal = Reader):
    db = request.state.db
    items, total = svc.list_reviews(db, principal.actor, principal.permissions, scope=scope,
                                    cycle_id=cycle_id, status=status_, page=page,
                                    page_size=page_size)
    me = svc.my_employee_id(db, principal.actor)
    return Page(items=[_review(db, r, principal, me) for r in items], total=total, page=page,
                page_size=page_size)


@router.get("/reviews/{review_id}", response_model=ReviewRead)
def get_review(review_id: uuid.UUID, request: Request, principal: Principal = Reader):
    db = request.state.db
    return _review(db, svc.get_review(db, principal.actor, principal.permissions, review_id),
                   principal)


@router.get("/reviews/{review_id}/events", response_model=list[ReviewEventRead])
def review_events(review_id: uuid.UUID, request: Request, principal: Principal = Reader):
    return svc.review_events(request.state.db, principal.actor, principal.permissions,
                             review_id)


@router.put("/reviews/{review_id}/self", response_model=ReviewRead)
def save_self(review_id: uuid.UUID, payload: SelfAssessmentInput, request: Request,
              principal: Principal = Reader):
    db = request.state.db
    return _review(db, svc.save_self(db, principal.actor, principal.permissions, review_id,
                                     payload), principal)


@router.put("/reviews/{review_id}/manager", response_model=ReviewRead)
def save_manager(review_id: uuid.UUID, payload: ManagerAssessmentInput, request: Request,
                 principal: Principal = Reader):
    db = request.state.db
    return _review(db, svc.save_manager(db, principal.actor, principal.permissions, review_id,
                                        payload), principal)


@router.post("/reviews/{review_id}/acknowledge", response_model=ReviewRead)
def acknowledge(review_id: uuid.UUID, payload: AcknowledgeInput, request: Request,
                principal: Principal = Reader):
    db = request.state.db
    return _review(db, svc.acknowledge(db, principal.actor, principal.permissions, review_id,
                                       payload), principal)


@router.post("/reviews/{review_id}/reopen", response_model=ReviewRead)
def reopen(review_id: uuid.UUID, payload: ReasonInput, request: Request,
           principal: Principal = Manager):
    db = request.state.db
    return _review(db, svc.reopen(db, principal.actor, principal.permissions, review_id,
                                  payload.note), principal)


@router.post("/reviews/{review_id}/skip-self", response_model=ReviewRead)
def skip_self(review_id: uuid.UUID, payload: ReasonInput, request: Request,
              principal: Principal = Manager):
    db = request.state.db
    return _review(db, svc.skip_self(db, principal.actor, principal.permissions, review_id,
                                     payload.note), principal)


@router.post("/reviews/{review_id}/reviewer", response_model=ReviewRead)
def reassign(review_id: uuid.UUID, payload: ReassignInput, request: Request,
             principal: Principal = Manager):
    db = request.state.db
    return _review(db, svc.reassign(db, principal.actor, principal.permissions, review_id,
                                    payload), principal)


# Goals ------------------------------------------------------------------------------------

@router.get("/goals", response_model=list[GoalRead])
def list_goals(request: Request, employee_id: uuid.UUID | None = None,
               cycle_id: uuid.UUID | None = None,
               status_: GoalStatus | None = Query(default=None, alias="status"),
               mine: bool = False, principal: Principal = Reader):
    db = request.state.db
    goals = svc.list_goals(db, principal.actor, principal.permissions, employee_id=employee_id,
                           cycle_id=cycle_id, status=status_, mine=mine)
    return [_goal(db, g, principal) for g in goals]


@router.post("/goals", response_model=GoalRead, status_code=status.HTTP_201_CREATED)
def create_goal(payload: GoalCreate, request: Request, principal: Principal = Reader):
    db = request.state.db
    return _goal(db, svc.create_goal(db, principal.actor, principal.permissions, payload),
                 principal)


@router.get("/goals/{goal_id}", response_model=GoalRead)
def get_goal(goal_id: uuid.UUID, request: Request, principal: Principal = Reader):
    db = request.state.db
    return _goal(db, svc.get_goal(db, principal.actor, principal.permissions, goal_id),
                 principal)


@router.patch("/goals/{goal_id}", response_model=GoalRead)
def update_goal(goal_id: uuid.UUID, payload: GoalUpdate, request: Request,
                principal: Principal = Reader):
    db = request.state.db
    return _goal(db, svc.update_goal(db, principal.actor, principal.permissions, goal_id,
                                     payload), principal)


@router.get("/goals/{goal_id}/check-ins", response_model=list[CheckInRead])
def check_ins(goal_id: uuid.UUID, request: Request, principal: Principal = Reader):
    return svc.goal_check_ins(request.state.db, principal.actor, principal.permissions, goal_id)


@router.post("/goals/{goal_id}/check-ins", response_model=GoalRead,
             status_code=status.HTTP_201_CREATED)
def add_check_in(goal_id: uuid.UUID, payload: CheckInCreate, request: Request,
                 principal: Principal = Reader):
    db = request.state.db
    return _goal(db, svc.check_in(db, principal.actor, principal.permissions, goal_id, payload),
                 principal)
