"""Actions the assistant may prepare. Each runs as the person who asked, through the same
service (and permission checks, and audit trail) as the screen that does the same thing.

``prepare`` checks the request and computes what the person sees before confirming: dates,
working days and balances come from RayHR's own rules, never from the model. ``execute``
re-checks everything, because time passes between a proposal and its confirmation.

Only the person's own records can be touched. There is deliberately no action for
decisions reserved for people: approving or rejecting anything, hiring or rejecting
candidates, performance ratings, terminations, disciplinary steps or pay.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleError, NotFoundError, PermissionDeniedError
from app.models import Course, LeaveRequest
from app.models.enums import ActionRisk
from app.schemas.learning import EnrolInput
from app.schemas.leave import LeaveRequestCreate
from app.services import learning, leave
from app.services.audit import Actor


@dataclass
class Prepared:
    title: str
    details: dict[str, Any]
    params: dict[str, Any]


@dataclass
class ActionDef:
    key: str
    label: str
    risk: ActionRisk
    permission: str
    href: str  # where the person can do it themselves (recommend level, and after it ran)
    prepare: Callable[[Session, Actor, frozenset[str], dict], Prepared]
    execute: Callable[[Session, Actor, frozenset[str], dict], dict]


def _fmt(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


def _span(start: date, end: date) -> str:
    return _fmt(start) if start == end else f"{_fmt(start)} – {_fmt(end)}"


def _days(n: float) -> str:
    return f"{n:g} working day{'' if n == 1 else 's'}"


# --- Request leave -----------------------------------------------------------------------

def _leave_input(params: dict) -> LeaveRequestCreate:
    try:
        return LeaveRequestCreate(
            leave_type_id=params["leave_type_id"], start_date=params["start_date"],
            end_date=params["end_date"], half_day=bool(params.get("half_day")),
            reason=params.get("reason") or None)
    except ValueError as exc:  # pydantic ValidationError is a ValueError
        msg = exc.errors()[0]["msg"] if hasattr(exc, "errors") else str(exc)
        raise BusinessRuleError(msg.removeprefix("Value error, ")) from exc


def prepare_leave(db: Session, actor: Actor, perms: frozenset[str], params: dict) -> Prepared:
    data = _leave_input(params)
    lt = leave.get_type(db, actor.organisation_id, data.leave_type_id)
    p = leave.preview(db, actor, perms, data)
    if p["problems"]:
        raise BusinessRuleError("; ".join(p["problems"]))
    approver = p["approver"]
    return Prepared(
        title=f"Request {_days(p['days'])} of {lt.name}, {_span(data.start_date, data.end_date)}",
        details={
            "leave_type": lt.name, "start_date": data.start_date.isoformat(),
            "end_date": data.end_date.isoformat(), "half_day": data.half_day,
            "days": p["days"], "balance_before": p["balance_before"],
            "balance_after": p["balance_after"], "reason": data.reason,
            "requires_approval": p["requires_approval"],
            "approver": approver.full_name if approver else None,
        },
        params={"leave_type_id": str(lt.id), "start_date": data.start_date.isoformat(),
                "end_date": data.end_date.isoformat(), "half_day": data.half_day,
                "reason": data.reason},
    )


def execute_leave(db: Session, actor: Actor, perms: frozenset[str], params: dict) -> dict:
    req = leave.submit_request(db, actor, perms, _leave_input(params))
    return {"leave_request_id": str(req.id), "status": req.status.value}


# --- Cancel leave ------------------------------------------------------------------------

def _own_request(db: Session, actor: Actor, perms: frozenset[str],
                 request_id: Any) -> LeaveRequest:
    try:
        rid = uuid.UUID(str(request_id))
    except ValueError as exc:
        raise NotFoundError("Leave request not found") from exc
    me = leave.caller_employee_id(db, actor)
    req = db.scalar(select(LeaveRequest).where(LeaveRequest.id == rid,
                                               LeaveRequest.organisation_id ==
                                               actor.organisation_id))
    # Only the person's own requests: HR's wider powers stay on the HR screens.
    if not req or req.employee_id != me:
        raise NotFoundError("Leave request not found among your own requests")
    if not leave.can_cancel(req, me, frozenset()):
        raise BusinessRuleError("Only pending leave, or approved leave that hasn't started, "
                                "can be cancelled")
    return req


def prepare_cancel(db: Session, actor: Actor, perms: frozenset[str], params: dict) -> Prepared:
    req = _own_request(db, actor, perms, params.get("leave_request_id"))
    return Prepared(
        title=f"Cancel {req.leave_type.name}, {_span(req.start_date, req.end_date)}",
        details={"leave_type": req.leave_type.name, "start_date": req.start_date.isoformat(),
                 "end_date": req.end_date.isoformat(), "days": float(req.days),
                 "status": req.status.value},
        params={"leave_request_id": str(req.id)},
    )


def execute_cancel(db: Session, actor: Actor, perms: frozenset[str], params: dict) -> dict:
    req = _own_request(db, actor, perms, params["leave_request_id"])
    req = leave.cancel_request(db, actor, perms, req.id)
    return {"leave_request_id": str(req.id), "status": req.status.value}


# --- Enrol in a course -------------------------------------------------------------------

def _enrollable(db: Session, actor: Actor, course_id: Any) -> Course:
    try:
        cid = uuid.UUID(str(course_id))
    except ValueError as exc:
        raise NotFoundError("Course not found") from exc
    course = db.scalar(select(Course).where(Course.id == cid,
                                            Course.organisation_id == actor.organisation_id))
    if not course or not course.is_active:
        raise NotFoundError("Course not found")
    if not course.self_enrol:
        raise BusinessRuleError("This course is open by assignment only")
    me = learning.my_employee_id(db, actor)
    if me is None:
        raise BusinessRuleError("Your account isn't linked to an employee record")
    return course


def prepare_enrol(db: Session, actor: Actor, perms: frozenset[str], params: dict) -> Prepared:
    course = _enrollable(db, actor, params.get("course_id"))
    mine, _ = learning.list_assignments(db, actor, perms, scope="mine", state="open",
                                        course_id=course.id)
    if mine:
        raise BusinessRuleError("You already have this course open")
    return Prepared(
        title=f"Enrol in {course.title}",
        details={"course": course.title, "code": course.code, "provider": course.provider,
                 "duration_minutes": course.duration_minutes,
                 "verification_required": course.verification_required},
        params={"course_id": str(course.id)},
    )


def execute_enrol(db: Session, actor: Actor, perms: frozenset[str], params: dict) -> dict:
    course = _enrollable(db, actor, params["course_id"])
    a = learning.enrol(db, actor, course.id, EnrolInput())
    return {"assignment_id": str(a.id), "status": a.status.value}


ACTIONS: dict[str, ActionDef] = {a.key: a for a in (
    ActionDef("request_leave", "Request leave", ActionRisk.MEDIUM, "leave.request", "/leave",
              prepare_leave, execute_leave),
    ActionDef("cancel_leave", "Cancel leave", ActionRisk.MEDIUM, "leave.request", "/leave",
              prepare_cancel, execute_cancel),
    ActionDef("enrol_course", "Enrol in a course", ActionRisk.LOW, "learning.participate",
              "/learning", prepare_enrol, execute_enrol),
)}


def check_permission(action: ActionDef, perms: frozenset[str]) -> None:
    if action.permission not in perms:
        raise PermissionDeniedError(f"Missing permission: {action.permission}")
