import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.deps import Principal, require, require_any
from app.schemas.common import Page
from app.schemas.learning import (
    AssignInput,
    AssignmentRead,
    AssignResult,
    CompleteInput,
    ComplianceReport,
    CourseCreate,
    CourseRead,
    CourseUpdate,
    EnrolInput,
    LearningSummary,
    ReasonInput,
    RecordCompletionInput,
    VerifyInput,
)
from app.services import learning as svc

router = APIRouter(prefix="/learning", tags=["learning"])
Reader = Depends(require_any("learning.participate", "learning.manage"))
Manager = Depends(require("learning.manage"))


def _courses(db, courses, p: Principal) -> list[CourseRead]:
    extras = svc.course_extras(db, p.actor, p.permissions, courses)
    return [CourseRead.model_validate(c).model_copy(update=extras[c.id]) for c in courses]


def _assignments(db, items, p: Principal) -> list[AssignmentRead]:
    extras = svc.assignment_extras(db, p.actor, p.permissions, items)
    return [AssignmentRead.model_validate(a).model_copy(update=extras[a.id]) for a in items]


def _one(db, a, p: Principal) -> AssignmentRead:
    return _assignments(db, [a], p)[0]


@router.get("/summary", response_model=LearningSummary)
def summary(request: Request, principal: Principal = Reader):
    return svc.summary(request.state.db, principal.actor, principal.permissions)


# Courses ----------------------------------------------------------------------------------

@router.get("/courses", response_model=list[CourseRead])
def list_courses(request: Request, include_archived: bool = False,
                 q: str | None = Query(default=None, max_length=100),
                 category: str | None = Query(default=None, max_length=60),
                 principal: Principal = Reader):
    db = request.state.db
    courses = svc.list_courses(db, principal.actor, principal.permissions,
                               include_archived=include_archived, q=q, category=category)
    return _courses(db, courses, principal)


@router.post("/courses", response_model=CourseRead, status_code=status.HTTP_201_CREATED)
def create_course(payload: CourseCreate, request: Request, principal: Principal = Manager):
    db = request.state.db
    return _courses(db, [svc.create_course(db, principal.actor, payload)], principal)[0]


@router.get("/courses/{course_id}", response_model=CourseRead)
def get_course(course_id: uuid.UUID, request: Request, principal: Principal = Reader):
    db = request.state.db
    course = svc.get_course(db, principal.actor, principal.permissions, course_id)
    return _courses(db, [course], principal)[0]


@router.put("/courses/{course_id}", response_model=CourseRead)
def update_course(course_id: uuid.UUID, payload: CourseUpdate, request: Request,
                  principal: Principal = Manager):
    db = request.state.db
    return _courses(db, [svc.update_course(db, principal.actor, course_id, payload)], principal)[0]


@router.post("/courses/{course_id}/archive", response_model=CourseRead)
def archive_course(course_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    course = svc.set_course_active(db, principal.actor, course_id, False)
    return _courses(db, [course], principal)[0]


@router.post("/courses/{course_id}/restore", response_model=CourseRead)
def restore_course(course_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    course = svc.set_course_active(db, principal.actor, course_id, True)
    return _courses(db, [course], principal)[0]


@router.post("/courses/{course_id}/enrol", response_model=AssignmentRead,
             status_code=status.HTTP_201_CREATED)
def enrol(course_id: uuid.UUID, payload: EnrolInput, request: Request,
          principal: Principal = Reader):
    db = request.state.db
    return _one(db, svc.enrol(db, principal.actor, course_id, payload), principal)


@router.post("/courses/{course_id}/assign-mandatory", response_model=AssignResult)
def assign_mandatory(course_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    out = svc.assign_mandatory(db, principal.actor, principal.permissions, course_id)
    return AssignResult(created=_assignments(db, out["created"], principal),
                        skipped=out["skipped"])


# Assignments ------------------------------------------------------------------------------

@router.get("/assignments", response_model=Page[AssignmentRead])
def list_assignments(request: Request, scope: Literal["mine", "team", "all"] = "mine",
                     state: Literal["open", "overdue", "to_verify", "completed",
                                    "cancelled"] | None = None,
                     course_id: uuid.UUID | None = None, employee_id: uuid.UUID | None = None,
                     page: int = Query(default=1, ge=1),
                     page_size: int = Query(default=50, ge=1, le=100),
                     principal: Principal = Reader):
    db = request.state.db
    items, total = svc.list_assignments(db, principal.actor, principal.permissions, scope=scope,
                                        state=state, course_id=course_id,
                                        employee_id=employee_id, page=page, page_size=page_size)
    return Page(items=_assignments(db, items, principal), total=total, page=page,
                page_size=page_size)


@router.post("/assignments", response_model=AssignResult, status_code=status.HTTP_201_CREATED)
def assign(payload: AssignInput, request: Request, principal: Principal = Reader):
    db = request.state.db
    out = svc.assign(db, principal.actor, principal.permissions, payload)
    return AssignResult(created=_assignments(db, out["created"], principal),
                        skipped=out["skipped"])


@router.post("/assignments/record", response_model=AssignmentRead,
             status_code=status.HTTP_201_CREATED)
def record_completion(payload: RecordCompletionInput, request: Request,
                      principal: Principal = Manager):
    db = request.state.db
    return _one(db, svc.record_completion(db, principal.actor, payload), principal)


@router.get("/assignments/{assignment_id}", response_model=AssignmentRead)
def get_assignment(assignment_id: uuid.UUID, request: Request, principal: Principal = Reader):
    db = request.state.db
    a = svc.get_assignment(db, principal.actor, principal.permissions, assignment_id)
    return _one(db, a, principal)


@router.post("/assignments/{assignment_id}/start", response_model=AssignmentRead)
def start(assignment_id: uuid.UUID, request: Request, principal: Principal = Reader):
    db = request.state.db
    return _one(db, svc.start(db, principal.actor, principal.permissions, assignment_id),
                principal)


@router.post("/assignments/{assignment_id}/complete", response_model=AssignmentRead)
def complete(assignment_id: uuid.UUID, payload: CompleteInput, request: Request,
             principal: Principal = Reader):
    db = request.state.db
    a = svc.complete(db, principal.actor, principal.permissions, assignment_id, payload)
    return _one(db, a, principal)


@router.post("/assignments/{assignment_id}/verify", response_model=AssignmentRead)
def verify(assignment_id: uuid.UUID, payload: VerifyInput, request: Request,
           principal: Principal = Reader):
    db = request.state.db
    a = svc.verify(db, principal.actor, principal.permissions, assignment_id, payload)
    return _one(db, a, principal)


@router.post("/assignments/{assignment_id}/cancel", response_model=AssignmentRead)
def cancel(assignment_id: uuid.UUID, payload: ReasonInput, request: Request,
           principal: Principal = Reader):
    db = request.state.db
    a = svc.cancel(db, principal.actor, principal.permissions, assignment_id, payload.reason)
    return _one(db, a, principal)


# Compliance -------------------------------------------------------------------------------

@router.get("/compliance", response_model=ComplianceReport)
def compliance(request: Request, principal: Principal = Reader):
    return svc.compliance(request.state.db, principal.actor, principal.permissions)
