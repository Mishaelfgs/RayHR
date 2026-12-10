"""Performance management: cycles, reviews and goals.

Guardrails:
  * Ratings are given by people. Every review write refuses non-user actors, and nothing
    here derives a rating from goal progress or any other data.
  * A review moves through a fixed sequence: self-assessment -> manager assessment ->
    employee acknowledgement -> completed. HR can skip the self-assessment or reopen a
    submitted review, always with a reason, and both are kept in ``review_events``.
  * Content is shown only to the people it is meant for: a self-assessment draft is
    private to its author, and a draft manager assessment and rating are private to the
    reviewer until submitted.
  * A closed cycle is read-only.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleError, ConflictError, NotFoundError, PermissionDeniedError
from app.models import (
    Employee,
    Goal,
    GoalCheckIn,
    PerformanceCycle,
    PerformanceReview,
    ReviewEvent,
    User,
)
from app.models.enums import ActorType, CycleStatus, EmploymentStatus, GoalStatus, ReviewStatus
from app.schemas.performance import (
    AcknowledgeInput,
    CheckInCreate,
    CycleCreate,
    CycleMini,
    CycleUpdate,
    GoalCreate,
    GoalUpdate,
    ManagerAssessmentInput,
    PerformanceSummary,
    ReassignInput,
    ReviewBrief,
    SelfAssessmentInput,
    check_cycle_dates,
)
from app.services import audit, notifications
from app.services.audit import Actor

R = ReviewStatus
RATING_LABELS = {1: "Unsatisfactory", 2: "Needs improvement", 3: "Meets expectations",
                 4: "Exceeds expectations", 5: "Outstanding"}
REVIEWABLE = (EmploymentStatus.ACTIVE, EmploymentStatus.ON_LEAVE)
MANAGE = "performance.manage"


def _now() -> datetime:
    return datetime.now(UTC)


def _require_person(actor: Actor, what: str) -> None:
    if actor.type != ActorType.USER:
        raise PermissionDeniedError(f"{what} is a human decision; automated actors cannot do it")


def my_employee_id(db: Session, actor: Actor) -> uuid.UUID | None:
    if actor.id is None:
        return None
    return db.scalar(select(User.employee_id).where(User.id == actor.id))


def _user_for(db: Session, employee_id: uuid.UUID | None) -> User | None:
    if employee_id is None:
        return None
    return db.scalar(select(User).where(User.employee_id == employee_id, User.is_active))


def _notify(db: Session, actor: Actor, employee_id: uuid.UUID | None, title: str,
            link: str, body: str | None = None) -> None:
    user = _user_for(db, employee_id)
    if user and user.id != actor.id:
        notifications.notify(db, organisation_id=actor.organisation_id, user_id=user.id,
                             category="performance", title=title, body=body, link=link)


# --- Cycles ------------------------------------------------------------------------------

def list_cycles(db: Session, actor: Actor, permissions: frozenset[str]) -> list:
    stmt = select(PerformanceCycle).where(
        PerformanceCycle.organisation_id == actor.organisation_id)
    if MANAGE not in permissions:
        stmt = stmt.where(PerformanceCycle.status != CycleStatus.DRAFT)
    return list(db.scalars(stmt.order_by(PerformanceCycle.starts_on.desc())))


def get_cycle(db: Session, actor: Actor, permissions: frozenset[str], cycle_id: uuid.UUID,
              *, lock: bool = False) -> PerformanceCycle:
    stmt = select(PerformanceCycle).where(PerformanceCycle.id == cycle_id,
                                          PerformanceCycle.organisation_id == actor.organisation_id)
    if lock:
        stmt = stmt.with_for_update()
    cycle = db.scalar(stmt)
    if not cycle or (cycle.status == CycleStatus.DRAFT and MANAGE not in permissions):
        raise NotFoundError("Cycle not found")
    return cycle


def cycle_extras(db: Session, cycle: PerformanceCycle, permissions: frozenset[str]) -> dict:
    rows = db.execute(select(PerformanceReview.status, func.count())
                      .where(PerformanceReview.cycle_id == cycle.id)
                      .group_by(PerformanceReview.status)).all()
    by_status = {s.value: 0 for s in ReviewStatus} | {s.value: n for s, n in rows}
    out = {"reviews_total": sum(by_status.values()), "by_status": by_status}
    if MANAGE in permissions:
        dist = dict(db.execute(
            select(PerformanceReview.rating, func.count())
            .where(PerformanceReview.cycle_id == cycle.id,
                   PerformanceReview.manager_submitted_at.is_not(None))
            .group_by(PerformanceReview.rating)).all())
        out["ratings"] = {str(k): dist.get(k, 0) for k in RATING_LABELS}
    return out


def _name_taken(db: Session, org_id: uuid.UUID, name: str, exclude: uuid.UUID | None = None):
    stmt = select(PerformanceCycle.id).where(PerformanceCycle.organisation_id == org_id,
                                             func.lower(PerformanceCycle.name) == name.lower())
    if exclude:
        stmt = stmt.where(PerformanceCycle.id != exclude)
    if db.scalar(stmt):
        raise ConflictError("A cycle with this name already exists")


def create_cycle(db: Session, actor: Actor, data: CycleCreate) -> PerformanceCycle:
    _require_person(actor, "Setting up a review cycle")
    name = data.name.strip()
    _name_taken(db, actor.organisation_id, name)
    cycle = PerformanceCycle(organisation_id=actor.organisation_id, name=name,
                             starts_on=data.starts_on, ends_on=data.ends_on,
                             self_review_due=data.self_review_due,
                             manager_review_due=data.manager_review_due)
    db.add(cycle)
    db.flush()
    audit.record(db, actor, action="performance.cycle_created", category="performance",
                 summary=f"Created review cycle {name}", entity_type="performance_cycle",
                 entity_id=cycle.id)
    db.commit()
    return cycle


def update_cycle(db: Session, actor: Actor, permissions: frozenset[str], cycle_id: uuid.UUID,
                 data: CycleUpdate) -> PerformanceCycle:
    _require_person(actor, "Changing a review cycle")
    cycle = get_cycle(db, actor, permissions, cycle_id, lock=True)
    if cycle.status == CycleStatus.CLOSED:
        raise BusinessRuleError("A closed cycle can't be changed")
    changes = {k: getattr(data, k) for k in data.model_fields_set}
    if cycle.status == CycleStatus.ACTIVE and {"starts_on", "ends_on"} & changes.keys():
        raise BusinessRuleError("The review period can't change once the cycle is active")
    if "name" in changes:
        if changes["name"] is None:
            raise BusinessRuleError("A cycle needs a name")
        changes["name"] = changes["name"].strip()
        _name_taken(db, actor.organisation_id, changes["name"], exclude=cycle.id)
    for key in ("starts_on", "ends_on"):
        if key in changes and changes[key] is None:
            raise BusinessRuleError("A cycle needs start and end dates")
    merged = {k: changes.get(k, getattr(cycle, k)) for k in
              ("starts_on", "ends_on", "self_review_due", "manager_review_due")}
    try:
        check_cycle_dates(*merged.values())
    except ValueError as exc:
        raise BusinessRuleError(str(exc)) from exc
    for k, v in changes.items():
        setattr(cycle, k, v)
    audit.record(db, actor, action="performance.cycle_updated", category="performance",
                 summary=f"Updated review cycle {cycle.name}", entity_type="performance_cycle",
                 entity_id=cycle.id, details={"fields": sorted(changes)})
    db.commit()
    return cycle


def _add_missing_reviews(db: Session, actor: Actor, cycle: PerformanceCycle) -> int:
    """One review per eligible employee (active or on leave, hired by the end of the
    period) who doesn't have one yet. The reviewer is their current line manager."""
    have = select(PerformanceReview.employee_id).where(PerformanceReview.cycle_id == cycle.id)
    emps = list(db.scalars(select(Employee).where(
        Employee.organisation_id == cycle.organisation_id,
        Employee.employment_status.in_(REVIEWABLE),
        Employee.hire_date <= cycle.ends_on,
        Employee.id.not_in(have))))
    managers = {m.id: m for m in db.scalars(select(Employee).where(
        Employee.id.in_({e.manager_id for e in emps if e.manager_id})))}
    for e in emps:
        mgr = managers.get(e.manager_id)
        reviewer = mgr.id if mgr and mgr.employment_status != EmploymentStatus.TERMINATED else None
        review = PerformanceReview(organisation_id=cycle.organisation_id, cycle_id=cycle.id,
                                   employee_id=e.id, reviewer_id=reviewer)
        db.add(review)
        db.flush()
        _event(db, actor, review, "created", None, R.SELF_ASSESSMENT)
        _notify(db, actor, e.id, f"Self-assessment open: {cycle.name}",
                f"/performance/reviews/{review.id}",
                body=f"Due {cycle.self_review_due:%d %b %Y}" if cycle.self_review_due else None)
    return len(emps)


def activate_cycle(db: Session, actor: Actor, permissions: frozenset[str],
                   cycle_id: uuid.UUID) -> tuple[PerformanceCycle, int]:
    _require_person(actor, "Starting a review cycle")
    cycle = get_cycle(db, actor, permissions, cycle_id, lock=True)
    if cycle.status != CycleStatus.DRAFT:
        raise BusinessRuleError("Only a draft cycle can be started")
    cycle.status = CycleStatus.ACTIVE
    cycle.activated_at = _now()
    created = _add_missing_reviews(db, actor, cycle)
    audit.record(db, actor, action="performance.cycle_activated", category="performance",
                 summary=f"Started review cycle {cycle.name} with {created} reviews",
                 entity_type="performance_cycle", entity_id=cycle.id,
                 details={"reviews_created": created})
    db.commit()
    return cycle, created


def sync_cycle(db: Session, actor: Actor, permissions: frozenset[str],
               cycle_id: uuid.UUID) -> tuple[PerformanceCycle, int]:
    _require_person(actor, "Adding reviews to a cycle")
    cycle = get_cycle(db, actor, permissions, cycle_id, lock=True)
    if cycle.status != CycleStatus.ACTIVE:
        raise BusinessRuleError("Reviews can only be added to an active cycle")
    created = _add_missing_reviews(db, actor, cycle)
    if created:
        audit.record(db, actor, action="performance.cycle_synced", category="performance",
                     summary=f"Added {created} reviews to {cycle.name}",
                     entity_type="performance_cycle", entity_id=cycle.id,
                     details={"reviews_created": created})
    db.commit()
    return cycle, created


def close_cycle(db: Session, actor: Actor, permissions: frozenset[str],
                cycle_id: uuid.UUID) -> PerformanceCycle:
    _require_person(actor, "Closing a review cycle")
    cycle = get_cycle(db, actor, permissions, cycle_id, lock=True)
    if cycle.status != CycleStatus.ACTIVE:
        raise BusinessRuleError("Only an active cycle can be closed")
    open_reviews = db.scalar(select(func.count()).where(
        PerformanceReview.cycle_id == cycle.id, PerformanceReview.status != R.COMPLETED)) or 0
    cycle.status = CycleStatus.CLOSED
    cycle.closed_at = _now()
    audit.record(db, actor, action="performance.cycle_closed", category="performance",
                 summary=f"Closed review cycle {cycle.name}", entity_type="performance_cycle",
                 entity_id=cycle.id, details={"unfinished_reviews": open_reviews})
    db.commit()
    return cycle


# --- Reviews -----------------------------------------------------------------------------

def _event(db: Session, actor: Actor, review: PerformanceReview, kind: str,
           from_status: ReviewStatus | None, to_status: ReviewStatus | None,
           note: str | None = None) -> None:
    db.add(ReviewEvent(organisation_id=review.organisation_id, review_id=review.id, kind=kind,
                       from_status=from_status.value if from_status else None,
                       to_status=to_status.value if to_status else None, note=note,
                       recorded_by_label=actor.label,
                       recorded_by_user_id=actor.id if actor.type == ActorType.USER else None))


def review_scope(db: Session, actor: Actor, permissions: frozenset[str]):
    if MANAGE in permissions:
        return None
    me = my_employee_id(db, actor)
    if me is None:
        return PerformanceReview.id.is_(None)
    return or_(PerformanceReview.employee_id == me, PerformanceReview.reviewer_id == me)


def get_review(db: Session, actor: Actor, permissions: frozenset[str], review_id: uuid.UUID,
               *, lock: bool = False) -> PerformanceReview:
    stmt = select(PerformanceReview).where(
        PerformanceReview.id == review_id,
        PerformanceReview.organisation_id == actor.organisation_id)
    scope = review_scope(db, actor, permissions)
    if scope is not None:
        stmt = stmt.where(scope)
    if lock:
        stmt = stmt.with_for_update(of=PerformanceReview)
    review = db.scalar(stmt)
    if not review:
        raise NotFoundError("Review not found")
    return review


def list_reviews(db: Session, actor: Actor, permissions: frozenset[str], *, scope: str,
                 cycle_id: uuid.UUID | None = None, status: ReviewStatus | None = None,
                 page: int = 1, page_size: int = 50) -> tuple[list, int]:
    me = my_employee_id(db, actor)
    stmt = select(PerformanceReview).join(
        Employee, PerformanceReview.employee_id == Employee.id).where(
        PerformanceReview.organisation_id == actor.organisation_id)
    if scope == "mine":
        stmt = stmt.where(PerformanceReview.employee_id == me)
    elif scope == "team":
        stmt = stmt.where(PerformanceReview.reviewer_id == me)
    elif MANAGE not in permissions:
        raise PermissionDeniedError("Only HR can see every review")
    if me is None and scope != "all":
        return [], 0
    if cycle_id:
        stmt = stmt.where(PerformanceReview.cycle_id == cycle_id)
    if status:
        stmt = stmt.where(PerformanceReview.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = list(db.scalars(stmt.order_by(Employee.last_name, Employee.first_name)
                            .offset((page - 1) * page_size).limit(page_size)))
    return items, total


def _reviewer_has_account(db: Session, review: PerformanceReview) -> bool:
    return _user_for(db, review.reviewer_id) is not None


def review_view(db: Session, actor: Actor, permissions: frozenset[str],
                review: PerformanceReview, me: uuid.UUID | None = None) -> dict:
    """What this caller may see and do. Returns overrides for ``ReviewRead``."""
    me = me if me is not None else my_employee_id(db, actor)
    is_employee = me is not None and review.employee_id == me
    is_reviewer = me is not None and review.reviewer_id == me
    manage = MANAGE in permissions
    viewer = "employee" if is_employee else "reviewer" if is_reviewer else "hr"
    active = review.cycle.status == CycleStatus.ACTIVE
    person = actor.type == ActorType.USER
    out: dict = {"viewer": viewer}

    # HR writes the manager assessment only when the reviewer has no RayHR account.
    hr_fallback = (manage and not is_employee and not is_reviewer
                   and not _reviewer_has_account(db, review))
    if not is_employee and review.self_submitted_at is None:
        out |= {"self_assessment": None, "self_rating": None}
    manager_released = review.status in (R.AWAITING_ACKNOWLEDGEMENT, R.COMPLETED)
    if not manager_released and not (is_reviewer or hr_fallback):
        out |= {"manager_assessment": None, "rating": None}

    out |= {
        "can_edit_self": person and active and is_employee and review.status == R.SELF_ASSESSMENT,
        "can_edit_manager": person and active and review.status == R.MANAGER_ASSESSMENT
        and (is_reviewer or hr_fallback),
        "can_acknowledge": person and active and is_employee
        and review.status == R.AWAITING_ACKNOWLEDGEMENT,
        "can_reopen": person and active and manage and not is_employee
        and review.status in (R.AWAITING_ACKNOWLEDGEMENT, R.COMPLETED),
        "can_skip_self": person and active and manage and not is_employee
        and review.status == R.SELF_ASSESSMENT,
        "can_reassign": person and active and manage and not is_employee
        and review.status in (R.SELF_ASSESSMENT, R.MANAGER_ASSESSMENT),
    }
    return out


def _guard(db: Session, actor: Actor, permissions: frozenset[str], review: PerformanceReview,
           flag: str, message: str) -> uuid.UUID | None:
    me = my_employee_id(db, actor)
    if not review_view(db, actor, permissions, review, me)[flag]:
        if review.cycle.status != CycleStatus.ACTIVE:
            raise BusinessRuleError("This review cycle is not active, so its reviews are read-only")
        raise PermissionDeniedError(message)
    return me


def save_self(db: Session, actor: Actor, permissions: frozenset[str], review_id: uuid.UUID,
              data: SelfAssessmentInput) -> PerformanceReview:
    _require_person(actor, "A self-assessment")
    review = get_review(db, actor, permissions, review_id, lock=True)
    _guard(db, actor, permissions, review, "can_edit_self",
           "Only the employee can write their self-assessment, before it is submitted")
    review.self_assessment = (data.text or "").strip() or None
    review.self_rating = data.self_rating
    if data.submit:
        review.self_submitted_at = _now()
        review.status = R.MANAGER_ASSESSMENT
        _event(db, actor, review, "self_submitted", R.SELF_ASSESSMENT, R.MANAGER_ASSESSMENT)
        audit.record(db, actor, action="performance.self_submitted", category="performance",
                     summary=f"Submitted self-assessment for {review.cycle.name}",
                     entity_type="performance_review", entity_id=review.id)
        _notify(db, actor, review.reviewer_id,
                f"Self-assessment ready: {review.employee.full_name}",
                f"/performance/reviews/{review.id}")
    db.commit()
    return review


def save_manager(db: Session, actor: Actor, permissions: frozenset[str], review_id: uuid.UUID,
                 data: ManagerAssessmentInput) -> PerformanceReview:
    _require_person(actor, "Rating performance")
    review = get_review(db, actor, permissions, review_id, lock=True)
    _guard(db, actor, permissions, review, "can_edit_manager",
           "Only the employee's reviewer can write this assessment")
    review.manager_assessment = (data.text or "").strip() or None
    review.rating = data.rating
    if data.submit:
        review.manager_submitted_at = _now()
        review.rated_by_user_id = actor.id
        review.status = R.AWAITING_ACKNOWLEDGEMENT
        _event(db, actor, review, "manager_submitted", R.MANAGER_ASSESSMENT,
               R.AWAITING_ACKNOWLEDGEMENT)
        audit.record(db, actor, action="performance.review_submitted", category="performance",
                     summary=f"Submitted the {review.cycle.name} review for "
                             f"{review.employee.full_name}",
                     entity_type="performance_review", entity_id=review.id)
        _notify(db, actor, review.employee_id, f"Your {review.cycle.name} review is ready",
                f"/performance/reviews/{review.id}",
                body="Read it and acknowledge that you've seen it.")
    db.commit()
    return review


def acknowledge(db: Session, actor: Actor, permissions: frozenset[str], review_id: uuid.UUID,
                data: AcknowledgeInput) -> PerformanceReview:
    _require_person(actor, "Acknowledging a review")
    review = get_review(db, actor, permissions, review_id, lock=True)
    _guard(db, actor, permissions, review, "can_acknowledge",
           "Only the employee can acknowledge their review once it is shared")
    review.employee_comment = (data.comment or "").strip() or None
    review.acknowledged_at = _now()
    review.status = R.COMPLETED
    _event(db, actor, review, "acknowledged", R.AWAITING_ACKNOWLEDGEMENT, R.COMPLETED,
           review.employee_comment)
    audit.record(db, actor, action="performance.review_acknowledged", category="performance",
                 summary=f"Acknowledged the {review.cycle.name} review",
                 entity_type="performance_review", entity_id=review.id)
    _notify(db, actor, review.reviewer_id,
            f"{review.employee.full_name} acknowledged their review",
            f"/performance/reviews/{review.id}")
    db.commit()
    return review


def reopen(db: Session, actor: Actor, permissions: frozenset[str], review_id: uuid.UUID,
           note: str) -> PerformanceReview:
    _require_person(actor, "Reopening a review")
    review = get_review(db, actor, permissions, review_id, lock=True)
    _guard(db, actor, permissions, review, "can_reopen", "Only HR can reopen a submitted review")
    before = review.status
    review.status = R.MANAGER_ASSESSMENT
    review.manager_submitted_at = None
    review.rated_by_user_id = None
    review.acknowledged_at = None
    _event(db, actor, review, "reopened", before, R.MANAGER_ASSESSMENT, note.strip())
    audit.record(db, actor, action="performance.review_reopened", category="performance",
                 summary=f"Reopened the {review.cycle.name} review for "
                         f"{review.employee.full_name}",
                 entity_type="performance_review", entity_id=review.id,
                 details={"from_status": before.value})
    _notify(db, actor, review.reviewer_id,
            f"Review reopened: {review.employee.full_name}", f"/performance/reviews/{review.id}",
            body=note.strip())
    db.commit()
    return review


def skip_self(db: Session, actor: Actor, permissions: frozenset[str], review_id: uuid.UUID,
              note: str) -> PerformanceReview:
    _require_person(actor, "Skipping a self-assessment")
    review = get_review(db, actor, permissions, review_id, lock=True)
    _guard(db, actor, permissions, review, "can_skip_self",
           "Only HR can move a review on without a self-assessment")
    review.status = R.MANAGER_ASSESSMENT
    review.self_assessment = None
    review.self_rating = None
    _event(db, actor, review, "self_skipped", R.SELF_ASSESSMENT, R.MANAGER_ASSESSMENT,
           note.strip())
    audit.record(db, actor, action="performance.self_skipped", category="performance",
                 summary=f"Skipped the self-assessment for {review.employee.full_name}",
                 entity_type="performance_review", entity_id=review.id)
    _notify(db, actor, review.reviewer_id,
            f"Review ready to write: {review.employee.full_name}",
            f"/performance/reviews/{review.id}")
    db.commit()
    return review


def reassign(db: Session, actor: Actor, permissions: frozenset[str], review_id: uuid.UUID,
             data: ReassignInput) -> PerformanceReview:
    _require_person(actor, "Changing a reviewer")
    review = get_review(db, actor, permissions, review_id, lock=True)
    _guard(db, actor, permissions, review, "can_reassign", "Only HR can change the reviewer")
    reviewer = db.scalar(select(Employee).where(Employee.id == data.reviewer_id,
                                                Employee.organisation_id == actor.organisation_id))
    if not reviewer or reviewer.employment_status == EmploymentStatus.TERMINATED:
        raise BusinessRuleError("Choose a current employee as the reviewer")
    if reviewer.id == review.employee_id:
        raise BusinessRuleError("Someone can't be their own reviewer")
    if reviewer.id == review.reviewer_id:
        raise BusinessRuleError("They are already the reviewer")
    old = review.reviewer.full_name if review.reviewer else "nobody"
    review.reviewer_id = reviewer.id
    # A draft written by the previous reviewer is not handed to the new one.
    review.manager_assessment = None
    review.rating = None
    _event(db, actor, review, "reviewer_changed", None, None,
           f"{old} → {reviewer.full_name}" + (f": {data.note.strip()}" if data.note else ""))
    audit.record(db, actor, action="performance.reviewer_changed", category="performance",
                 summary=f"Changed the reviewer for {review.employee.full_name}",
                 entity_type="performance_review", entity_id=review.id,
                 details={"reviewer_id": str(reviewer.id)})
    _notify(db, actor, reviewer.id, f"You're reviewing {review.employee.full_name}",
            f"/performance/reviews/{review.id}")
    db.commit()
    db.refresh(review)
    return review


def review_events(db: Session, actor: Actor, permissions: frozenset[str],
                  review_id: uuid.UUID) -> list:
    review = get_review(db, actor, permissions, review_id)
    return list(db.scalars(select(ReviewEvent).where(ReviewEvent.review_id == review.id)
                           .order_by(ReviewEvent.recorded_at.desc(), ReviewEvent.id)))


# --- Goals -------------------------------------------------------------------------------

def goal_scope(db: Session, actor: Actor, permissions: frozenset[str]):
    """None = all goals; otherwise your own and your direct reports'."""
    if MANAGE in permissions:
        return None
    me = my_employee_id(db, actor)
    if me is None:
        return Goal.id.is_(None)
    reports = select(Employee.id).where(Employee.manager_id == me)
    return or_(Goal.employee_id == me, Goal.employee_id.in_(reports))


def _can_manage_goals_for(db: Session, actor: Actor, permissions: frozenset[str],
                          employee: Employee) -> bool:
    if MANAGE in permissions:
        return True
    me = my_employee_id(db, actor)
    return me is not None and (employee.id == me or employee.manager_id == me)


def get_goal(db: Session, actor: Actor, permissions: frozenset[str], goal_id: uuid.UUID,
             *, lock: bool = False) -> Goal:
    stmt = select(Goal).where(Goal.id == goal_id, Goal.organisation_id == actor.organisation_id)
    scope = goal_scope(db, actor, permissions)
    if scope is not None:
        stmt = stmt.where(scope)
    if lock:
        stmt = stmt.with_for_update(of=Goal)
    goal = db.scalar(stmt)
    if not goal:
        raise NotFoundError("Goal not found")
    return goal


def list_goals(db: Session, actor: Actor, permissions: frozenset[str], *,
               employee_id: uuid.UUID | None = None, cycle_id: uuid.UUID | None = None,
               status: GoalStatus | None = None, mine: bool = False) -> list:
    stmt = select(Goal).join(Employee, Goal.employee_id == Employee.id).where(
        Goal.organisation_id == actor.organisation_id)
    scope = goal_scope(db, actor, permissions)
    if scope is not None:
        stmt = stmt.where(scope)
    if mine:
        stmt = stmt.where(Goal.employee_id == my_employee_id(db, actor))
    if employee_id:
        stmt = stmt.where(Goal.employee_id == employee_id)
    if cycle_id:
        stmt = stmt.where(Goal.cycle_id == cycle_id)
    if status:
        stmt = stmt.where(Goal.status == status)
    return list(db.scalars(stmt.order_by(Employee.last_name, Goal.due_date.nulls_last(),
                                         Goal.created_at).limit(500)))


def goal_extras(db: Session, actor: Actor, permissions: frozenset[str], goal: Goal) -> dict:
    return {"can_edit": _can_manage_goals_for(db, actor, permissions, goal.employee)
            and goal.status not in (GoalStatus.COMPLETED, GoalStatus.CANCELLED)}


def _check_cycle_for_goal(db: Session, actor: Actor, cycle_id: uuid.UUID | None) -> None:
    if cycle_id is None:
        return
    cycle = db.scalar(select(PerformanceCycle).where(
        PerformanceCycle.id == cycle_id, PerformanceCycle.organisation_id == actor.organisation_id))
    if not cycle or cycle.status != CycleStatus.ACTIVE:
        raise BusinessRuleError("Goals can only be linked to an active review cycle")


def create_goal(db: Session, actor: Actor, permissions: frozenset[str],
                data: GoalCreate) -> Goal:
    emp_id = data.employee_id or my_employee_id(db, actor)
    if emp_id is None:
        raise BusinessRuleError("Your account isn't linked to an employee record")
    emp = db.scalar(select(Employee).where(Employee.id == emp_id,
                                           Employee.organisation_id == actor.organisation_id))
    if not emp or not _can_manage_goals_for(db, actor, permissions, emp):
        raise NotFoundError("Employee not found")
    if emp.employment_status == EmploymentStatus.TERMINATED:
        raise BusinessRuleError("Goals can't be set for someone who has left")
    _check_cycle_for_goal(db, actor, data.cycle_id)
    goal = Goal(organisation_id=actor.organisation_id, employee_id=emp.id,
                cycle_id=data.cycle_id, title=data.title.strip(),
                description=(data.description or "").strip() or None, due_date=data.due_date,
                created_by_user_id=actor.id if actor.type == ActorType.USER else None)
    db.add(goal)
    db.flush()
    audit.record(db, actor, action="performance.goal_created", category="performance",
                 summary=f"Set goal \"{goal.title}\" for {emp.full_name}", entity_type="goal",
                 entity_id=goal.id)
    if emp.manager_id and my_employee_id(db, actor) == emp.manager_id:
        _notify(db, actor, emp.id, f"New goal: {goal.title}", "/performance?tab=goals")
    db.commit()
    db.refresh(goal)
    return goal


def update_goal(db: Session, actor: Actor, permissions: frozenset[str], goal_id: uuid.UUID,
                data: GoalUpdate) -> Goal:
    goal = get_goal(db, actor, permissions, goal_id, lock=True)
    if not goal_extras(db, actor, permissions, goal)["can_edit"]:
        raise BusinessRuleError("A completed or cancelled goal can't be edited")
    changes = {k: getattr(data, k) for k in data.model_fields_set}
    if "title" in changes:
        if not (changes["title"] or "").strip():
            raise BusinessRuleError("A goal needs a title")
        changes["title"] = changes["title"].strip()
    if "cycle_id" in changes and changes["cycle_id"] != goal.cycle_id:
        _check_cycle_for_goal(db, actor, changes["cycle_id"])
    if "description" in changes:
        changes["description"] = (changes["description"] or "").strip() or None
    for k, v in changes.items():
        setattr(goal, k, v)
    audit.record(db, actor, action="performance.goal_updated", category="performance",
                 summary=f"Updated goal \"{goal.title}\"", entity_type="goal", entity_id=goal.id,
                 details={"fields": sorted(changes)})
    db.commit()
    db.refresh(goal)
    return goal


def check_in(db: Session, actor: Actor, permissions: frozenset[str], goal_id: uuid.UUID,
             data: CheckInCreate) -> Goal:
    goal = get_goal(db, actor, permissions, goal_id, lock=True)
    if not _can_manage_goals_for(db, actor, permissions, goal.employee):
        raise PermissionDeniedError("You can't update this goal")
    closed = (GoalStatus.COMPLETED, GoalStatus.CANCELLED)
    note = (data.note or "").strip() or None
    if goal.status in closed and data.status not in closed and not note:
        raise BusinessRuleError("Add a note to say why this goal is being reopened")
    db.add(GoalCheckIn(organisation_id=goal.organisation_id, goal_id=goal.id,
                       progress=data.progress, status=data.status, note=note,
                       recorded_by_label=actor.label,
                       recorded_by_user_id=actor.id if actor.type == ActorType.USER else None))
    before = goal.status
    goal.progress = data.progress
    goal.status = data.status
    audit.record(db, actor, action="performance.goal_check_in", category="performance",
                 summary=f"Checked in on goal \"{goal.title}\": {data.progress}%",
                 entity_type="goal", entity_id=goal.id,
                 details={"from_status": before.value, "status": data.status.value,
                          "progress": data.progress})
    db.commit()
    db.refresh(goal)
    return goal


def goal_check_ins(db: Session, actor: Actor, permissions: frozenset[str],
                   goal_id: uuid.UUID) -> list:
    goal = get_goal(db, actor, permissions, goal_id)
    return list(db.scalars(select(GoalCheckIn).where(GoalCheckIn.goal_id == goal.id)
                           .order_by(GoalCheckIn.recorded_at.desc(), GoalCheckIn.id)))


# --- Summary -----------------------------------------------------------------------------

def summary(db: Session, actor: Actor, permissions: frozenset[str]) -> PerformanceSummary:
    me = my_employee_id(db, actor)
    active = db.scalar(select(PerformanceCycle).where(
        PerformanceCycle.organisation_id == actor.organisation_id,
        PerformanceCycle.status == CycleStatus.ACTIVE)
        .order_by(PerformanceCycle.starts_on.desc()).limit(1))
    my_review = None
    to_write = to_ack = open_goals = team_goals = at_risk = 0
    open_states = (GoalStatus.NOT_STARTED, GoalStatus.ON_TRACK, GoalStatus.AT_RISK)
    if me is not None:
        if active:
            r = db.scalar(select(PerformanceReview).where(
                PerformanceReview.cycle_id == active.id, PerformanceReview.employee_id == me))
            if r:
                my_review = ReviewBrief(id=r.id, status=r.status, cycle_name=active.name)
        to_write = db.scalar(select(func.count()).select_from(PerformanceReview)
                             .join(PerformanceCycle)
                             .where(PerformanceReview.reviewer_id == me,
                                    PerformanceReview.status == R.MANAGER_ASSESSMENT,
                                    PerformanceCycle.status == CycleStatus.ACTIVE)) or 0
        to_ack = db.scalar(select(func.count()).select_from(PerformanceReview)
                           .join(PerformanceCycle)
                           .where(PerformanceReview.employee_id == me,
                                  PerformanceReview.status == R.AWAITING_ACKNOWLEDGEMENT,
                                  PerformanceCycle.status == CycleStatus.ACTIVE)) or 0
        open_goals = db.scalar(select(func.count()).where(
            Goal.employee_id == me, Goal.status.in_(open_states))) or 0
        reports = select(Employee.id).where(Employee.manager_id == me)
        team_goals = db.scalar(select(func.count()).where(
            Goal.employee_id.in_(reports), Goal.status.in_(open_states))) or 0
    scope = goal_scope(db, actor, permissions)
    stmt = select(func.count()).select_from(Goal).where(
        Goal.organisation_id == actor.organisation_id, Goal.status == GoalStatus.AT_RISK)
    if scope is not None:
        stmt = stmt.where(scope)
    at_risk = db.scalar(stmt) or 0
    return PerformanceSummary(
        active_cycle=CycleMini.model_validate(active) if active else None,
        my_review=my_review, reviews_to_write=to_write,
        reviews_to_acknowledge=to_ack, open_goals=open_goals, team_open_goals=team_goals,
        goals_at_risk=at_risk)
