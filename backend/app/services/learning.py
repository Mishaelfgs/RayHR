"""Learning: course catalogue, assignments, completions and mandatory-course compliance.

Guardrails:
  * Completion is reported by the person or recorded by HR with a note. Where a course
    asks for verification, a person (the line manager or HR) confirms it; nobody verifies
    their own completion and automated actors can't report, verify or record completions.
  * Expiry is plain date arithmetic: completion date + the course's validity in months,
    fixed at the time of completion.
  * Line managers assign and verify only for their direct reports; HR (learning.manage)
    for anyone. Every change is in the audit trail.
"""

import calendar
import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.automation.events import emit
from app.core.errors import BusinessRuleError, ConflictError, NotFoundError, PermissionDeniedError
from app.models import Course, CourseAssignment, Department, Employee, User
from app.models.enums import ActorType, AssignmentSource, AssignmentStatus, EmploymentStatus
from app.schemas.learning import (
    AssignInput,
    CompleteInput,
    ComplianceItem,
    ComplianceReport,
    CourseCompliance,
    CourseCreate,
    CourseMini,
    CourseUpdate,
    EnrolInput,
    LearningSummary,
    RecordCompletionInput,
    SkippedAssignment,
    VerifyInput,
)
from app.schemas.people import EmployeeRef
from app.services import audit, notifications
from app.services.attendance import local_date, org_tz
from app.services.audit import Actor

S = AssignmentStatus
OPEN = (S.ASSIGNED, S.IN_PROGRESS, S.AWAITING_VERIFICATION)
MANAGE = "learning.manage"
ASSIGNABLE = (EmploymentStatus.ACTIVE, EmploymentStatus.ONBOARDING, EmploymentStatus.ON_LEAVE)
EXPECTED = (EmploymentStatus.ACTIVE, EmploymentStatus.ONBOARDING)  # compliance audience
EXPIRING_DAYS = 30


def _now() -> datetime:
    return datetime.now(UTC)


def today(db: Session, org_id: uuid.UUID) -> date:
    return local_date(_now(), org_tz(db, org_id))


def add_months(d: date, months: int) -> date:
    """Same day ``months`` later, clamped to the end of a shorter month (31 Jan + 1 = 28 Feb)."""
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def expiry_for(course: Course, completed_on: date) -> date | None:
    return add_months(completed_on, course.validity_months) if course.validity_months else None


def _require_person(actor: Actor, what: str) -> None:
    if actor.type != ActorType.USER:
        raise PermissionDeniedError(f"{what} is for people; automated actors cannot do it")


def my_employee_id(db: Session, actor: Actor) -> uuid.UUID | None:
    if actor.id is None:
        return None
    return db.scalar(select(User.employee_id).where(User.id == actor.id))


def _user_for(db: Session, employee_id: uuid.UUID) -> User | None:
    return db.scalar(select(User).where(User.employee_id == employee_id, User.is_active))


def _notify(db: Session, actor: Actor, employee_id: uuid.UUID, title: str,
            body: str | None = None) -> None:
    user = _user_for(db, employee_id)
    if user and user.id != actor.id:
        notifications.notify(db, organisation_id=actor.organisation_id, user_id=user.id,
                             category="learning", title=title, body=body, link="/learning")


def _emit_completed(db: Session, actor: Actor, a: CourseAssignment) -> None:
    emit(db, actor, "learning.completed", employee=a.employee, subject_type="course_assignment",
         subject_id=a.id, extra={"course.title": a.course.title, "course.code": a.course.code,
                                 "course.mandatory": "yes" if a.course.mandatory else "no"})


def _manages(emp: Employee, me: uuid.UUID | None) -> bool:
    return me is not None and emp.manager_id == me


# --- Courses -------------------------------------------------------------------------------

def _course(db: Session, actor: Actor, course_id: uuid.UUID, *, lock: bool = False) -> Course:
    stmt = select(Course).where(Course.id == course_id,
                                Course.organisation_id == actor.organisation_id)
    if lock:
        stmt = stmt.with_for_update()
    course = db.scalar(stmt)
    if not course:
        raise NotFoundError("Course not found")
    return course


def get_course(db: Session, actor: Actor, permissions: frozenset[str],
               course_id: uuid.UUID) -> Course:
    course = _course(db, actor, course_id)
    if not course.is_active and MANAGE not in permissions:
        raise NotFoundError("Course not found")
    return course


def list_courses(db: Session, actor: Actor, permissions: frozenset[str], *,
                 include_archived: bool = False, q: str | None = None,
                 category: str | None = None) -> list[Course]:
    stmt = select(Course).where(Course.organisation_id == actor.organisation_id)
    if not (include_archived and MANAGE in permissions):
        stmt = stmt.where(Course.is_active)
    if category:
        stmt = stmt.where(func.lower(Course.category) == category.lower())
    for word in (q or "").split()[:5]:
        like = f"%{word}%"
        stmt = stmt.where(or_(Course.title.ilike(like), Course.code.ilike(like),
                              Course.category.ilike(like), Course.provider.ilike(like)))
    return list(db.scalars(stmt.order_by(Course.mandatory.desc(), Course.title)))


def course_extras(db: Session, actor: Actor, permissions: frozenset[str],
                  courses: list[Course]) -> dict[uuid.UUID, dict]:
    """Per-viewer fields for a list of courses, in two queries."""
    out: dict[uuid.UUID, dict] = {c.id: {} for c in courses}
    if not courses:
        return out
    ids = list(out)
    me = my_employee_id(db, actor)
    mine: dict[uuid.UUID, CourseAssignment] = {}
    if me:
        rows = db.scalars(select(CourseAssignment).where(
            CourseAssignment.employee_id == me, CourseAssignment.course_id.in_(ids),
            CourseAssignment.status != S.CANCELLED).order_by(CourseAssignment.created_at))
        for a in rows:  # an open assignment wins over earlier completions
            if a.course_id not in mine or a.status in OPEN or mine[a.course_id].status not in OPEN:
                mine[a.course_id] = a
    for c in courses:
        a = mine.get(c.id)
        out[c.id] |= {
            "my_assignment_id": a.id if a else None,
            "my_status": a.status if a else None,
            "can_enrol": bool(me and c.is_active and c.self_enrol and not (a and a.status in OPEN)),
        }
    if MANAGE in permissions:
        rows = db.execute(select(CourseAssignment.course_id, CourseAssignment.status, func.count())
                          .where(CourseAssignment.course_id.in_(ids))
                          .group_by(CourseAssignment.course_id, CourseAssignment.status)).all()
        for cid, st, n in rows:
            key = "open_assignments" if st in OPEN else "completions" if st == S.COMPLETED else None
            if key:
                out[cid][key] = out[cid].get(key, 0) + n
    return out


def _check_departments(db: Session, org_id: uuid.UUID, ids: list[uuid.UUID]) -> list[str]:
    ids = list(dict.fromkeys(ids))
    if ids:
        found = set(db.scalars(select(Department.id).where(Department.organisation_id == org_id,
                                                           Department.id.in_(ids))))
        if len(found) != len(ids):
            raise BusinessRuleError("One or more departments were not found")
    return [str(i) for i in ids]


def _apply(course: Course, data: CourseUpdate | CourseCreate, departments: list[str]) -> None:
    course.title = data.title.strip()
    course.description = (data.description or "").strip() or None
    course.category = (data.category or "").strip() or None
    course.delivery = data.delivery
    course.provider = (data.provider or "").strip() or None
    course.url = data.url
    course.duration_minutes = data.duration_minutes
    course.validity_months = data.validity_months
    course.verification_required = data.verification_required
    course.self_enrol = data.self_enrol
    course.mandatory = data.mandatory
    course.mandatory_department_ids = departments if data.mandatory else []
    course.due_days = data.due_days


def _snapshot(c: Course) -> dict:
    return {k: getattr(c, k) for k in (
        "title", "category", "delivery", "provider", "url", "duration_minutes", "validity_months",
        "verification_required", "self_enrol", "mandatory", "mandatory_department_ids",
        "due_days")} | {"delivery": c.delivery.value}


def create_course(db: Session, actor: Actor, data: CourseCreate) -> Course:
    _require_person(actor, "Adding a course")
    code = data.code.strip().upper()
    if db.scalar(select(Course.id).where(Course.organisation_id == actor.organisation_id,
                                         func.upper(Course.code) == code)):
        raise ConflictError(f"A course with code {code} already exists")
    course = Course(organisation_id=actor.organisation_id, code=code,
                    created_by_user_id=actor.id)
    _apply(course, data, _check_departments(db, actor.organisation_id,
                                            data.mandatory_department_ids))
    db.add(course)
    db.flush()
    audit.record(db, actor, action="learning.course_created", category="learning",
                 summary=f"Added course {code} {course.title}", entity_type="course",
                 entity_id=course.id, details=_snapshot(course))
    db.commit()
    return course


def update_course(db: Session, actor: Actor, course_id: uuid.UUID, data: CourseUpdate) -> Course:
    _require_person(actor, "Changing a course")
    course = _course(db, actor, course_id, lock=True)
    before = _snapshot(course)
    _apply(course, data, _check_departments(db, actor.organisation_id,
                                            data.mandatory_department_ids))
    after = _snapshot(course)
    changed = {k: {"from": before[k], "to": after[k]} for k in after if before[k] != after[k]}
    if changed:
        audit.record(db, actor, action="learning.course_updated", category="learning",
                     summary=f"Updated course {course.code}", entity_type="course",
                     entity_id=course.id, details={"changes": changed})
    db.commit()
    return course


def set_course_active(db: Session, actor: Actor, course_id: uuid.UUID, active: bool) -> Course:
    """Archived courses keep their history and open assignments, but can't be newly
    assigned or enrolled in and leave the compliance report."""
    _require_person(actor, "Archiving a course")
    course = _course(db, actor, course_id, lock=True)
    if course.is_active != active:
        course.is_active = active
        audit.record(db, actor, action="learning.course_" + ("restored" if active else "archived"),
                     category="learning",
                     summary=f"{'Restored' if active else 'Archived'} course {course.code}",
                     entity_type="course", entity_id=course.id)
    db.commit()
    return course


# --- Assignments ---------------------------------------------------------------------------

def _open_for(db: Session, employee_id: uuid.UUID, course_id: uuid.UUID) -> CourseAssignment | None:
    return db.scalar(select(CourseAssignment).where(
        CourseAssignment.employee_id == employee_id, CourseAssignment.course_id == course_id,
        CourseAssignment.status.in_(OPEN)).with_for_update(of=CourseAssignment))


def _check_due(due: date | None, now: date) -> None:
    if due and due < now:
        raise BusinessRuleError("The due date can't be in the past")


def _new_assignment(db: Session, actor: Actor, course: Course, emp: Employee,
                    source: AssignmentSource, due: date | None, note: str | None,
                    me: uuid.UUID | None) -> CourseAssignment:
    a = CourseAssignment(organisation_id=actor.organisation_id, employee_id=emp.id,
                         course_id=course.id, source=source, status=S.ASSIGNED, due_date=due,
                         note=note, assigned_by_user_id=actor.id)
    db.add(a)
    db.flush()
    a.employee, a.course = emp, course
    who = "Enrolled in" if source == AssignmentSource.SELF else "Assigned"
    audit.record(db, actor, action="learning.assigned", category="learning",
                 summary=f"{who} {course.code} {course.title}"
                         + ("" if emp.id == me else f" for {emp.full_name}"),
                 entity_type="course_assignment", entity_id=a.id,
                 details={"course": course.code, "employee_id": str(emp.id),
                          "source": source.value, "due_date": due.isoformat() if due else None})
    if source != AssignmentSource.SELF:
        _notify(db, actor, emp.id, f"New course: {course.title}",
                f"Due {due.isoformat()}" if due else None)
    return a


def assign(db: Session, actor: Actor, permissions: frozenset[str], data: AssignInput,
           *, due_override: dict[uuid.UUID, date] | None = None) -> dict:
    _require_person(actor, "Assigning a course")
    course = _course(db, actor, data.course_id)
    if not course.is_active:
        raise BusinessRuleError("This course is archived")
    now = today(db, actor.organisation_id)
    _check_due(data.due_date, now)
    ids = list(dict.fromkeys(data.employee_ids))
    emps = list(db.scalars(select(Employee).where(Employee.organisation_id == actor.organisation_id,
                                                  Employee.id.in_(ids))))
    if len(emps) != len(ids):
        raise NotFoundError("One or more employees were not found")
    me = my_employee_id(db, actor)
    manage = MANAGE in permissions
    for e in emps:
        if not manage and not _manages(e, me):
            raise PermissionDeniedError("You can assign courses only to your direct reports")
    note = (data.note or "").strip() or None
    created, skipped = [], []
    for e in sorted(emps, key=lambda x: (x.last_name, x.first_name)):
        if e.employment_status not in ASSIGNABLE:
            skipped.append(SkippedAssignment(employee=EmployeeRef.model_validate(e),
                                             reason="Not currently employed"))
        elif _open_for(db, e.id, course.id):
            skipped.append(SkippedAssignment(employee=EmployeeRef.model_validate(e),
                                             reason="Already has this course open"))
        else:
            due = (due_override or {}).get(e.id) or data.due_date \
                or now + timedelta(days=course.due_days)
            source = AssignmentSource.MANAGER if _manages(e, me) else AssignmentSource.HR
            created.append(_new_assignment(db, actor, course, e, source, due, note, me))
    db.commit()
    return {"created": created, "skipped": skipped}


def enrol(db: Session, actor: Actor, course_id: uuid.UUID, data: EnrolInput) -> CourseAssignment:
    _require_person(actor, "Enrolling")
    me = my_employee_id(db, actor)
    if me is None:
        raise BusinessRuleError("Your account isn't linked to an employee record")
    course = _course(db, actor, course_id)
    if not course.is_active or not course.self_enrol:
        raise BusinessRuleError("This course is open by assignment only")
    _check_due(data.due_date, today(db, actor.organisation_id))
    if _open_for(db, me, course.id):
        raise ConflictError("You already have this course open")
    emp = db.get(Employee, me)
    a = _new_assignment(db, actor, course, emp, AssignmentSource.SELF, data.due_date, None, me)
    db.commit()
    return a


def get_assignment(db: Session, actor: Actor, permissions: frozenset[str],
                   assignment_id: uuid.UUID, *, lock: bool = False) -> CourseAssignment:
    stmt = select(CourseAssignment).where(
        CourseAssignment.id == assignment_id,
        CourseAssignment.organisation_id == actor.organisation_id)
    if lock:
        stmt = stmt.with_for_update(of=CourseAssignment)
    a = db.scalar(stmt)
    me = my_employee_id(db, actor)
    if not a or not (MANAGE in permissions or a.employee_id == me or _manages(a.employee, me)):
        raise NotFoundError("Assignment not found")
    return a


def _own(db: Session, actor: Actor, a: CourseAssignment) -> None:
    _require_person(actor, "Reporting progress")
    if a.employee_id != my_employee_id(db, actor):
        raise PermissionDeniedError("Only the person taking the course can do this")


def start(db: Session, actor: Actor, permissions: frozenset[str],
          assignment_id: uuid.UUID) -> CourseAssignment:
    a = get_assignment(db, actor, permissions, assignment_id, lock=True)
    _own(db, actor, a)
    if a.status != S.ASSIGNED:
        raise BusinessRuleError("This course has already been started")
    a.status, a.started_at = S.IN_PROGRESS, _now()
    audit.record(db, actor, action="learning.started", category="learning",
                 summary=f"Started {a.course.code} {a.course.title}",
                 entity_type="course_assignment", entity_id=a.id)
    db.commit()
    return a


def _check_completed_on(db: Session, actor: Actor, emp: Employee, d: date) -> None:
    if d > today(db, actor.organisation_id):
        raise BusinessRuleError("The completion date can't be in the future")
    if d < emp.hire_date:
        raise BusinessRuleError("The completion date can't be before the hire date")


def complete(db: Session, actor: Actor, permissions: frozenset[str], assignment_id: uuid.UUID,
             data: CompleteInput) -> CourseAssignment:
    a = get_assignment(db, actor, permissions, assignment_id, lock=True)
    _own(db, actor, a)
    if a.status not in (S.ASSIGNED, S.IN_PROGRESS):
        raise BusinessRuleError("This course isn't open for completion")
    _check_completed_on(db, actor, a.employee, data.completed_on)
    a.completed_on = data.completed_on
    a.completion_note = (data.note or "").strip() or None
    a.submitted_at = _now()
    a.started_at = a.started_at or a.submitted_at
    a.decision_note = None
    if a.course.verification_required:
        a.status = S.AWAITING_VERIFICATION
        mgr = a.employee.manager_id
        if mgr:
            _notify(db, actor, mgr, f"{a.employee.full_name} completed {a.course.title}",
                    "Please confirm the completion.")
    else:
        a.status = S.COMPLETED
        a.expires_on = expiry_for(a.course, a.completed_on)
        _emit_completed(db, actor, a)
    audit.record(db, actor, action="learning.completed", category="learning",
                 summary=f"Reported completing {a.course.code} {a.course.title}"
                         + (" (awaiting verification)"
                            if a.status == S.AWAITING_VERIFICATION else ""),
                 entity_type="course_assignment", entity_id=a.id,
                 details={"completed_on": a.completed_on.isoformat(),
                          "expires_on": a.expires_on.isoformat() if a.expires_on else None})
    db.commit()
    return a


def _can_verify(a: CourseAssignment, permissions: frozenset[str], me: uuid.UUID | None) -> bool:
    return a.status == S.AWAITING_VERIFICATION and a.employee_id != me and (
        MANAGE in permissions or _manages(a.employee, me))


def verify(db: Session, actor: Actor, permissions: frozenset[str], assignment_id: uuid.UUID,
           data: VerifyInput) -> CourseAssignment:
    _require_person(actor, "Verifying a completion")
    a = get_assignment(db, actor, permissions, assignment_id, lock=True)
    me = my_employee_id(db, actor)
    if a.status != S.AWAITING_VERIFICATION:
        raise BusinessRuleError("This completion isn't waiting for verification")
    if a.employee_id == me:
        raise PermissionDeniedError("You can't verify your own completion")
    if not _can_verify(a, permissions, me):
        raise PermissionDeniedError("Only their line manager or HR can verify this")
    note = (data.note or "").strip() or None
    if data.decision == "reject" and not note:
        raise BusinessRuleError("Say why the completion isn't confirmed")
    a.decision_note = note
    if data.decision == "approve":
        a.status, a.verified_by_user_id, a.verified_at = S.COMPLETED, actor.id, _now()
        a.expires_on = expiry_for(a.course, a.completed_on)
        title = f"Completion confirmed: {a.course.title}"
        _emit_completed(db, actor, a)
    else:
        reported = a.completed_on
        a.status, a.completed_on, a.submitted_at = S.IN_PROGRESS, None, None
        title = f"Completion not confirmed: {a.course.title}"
    action = "approved" if data.decision == "approve" else "rejected"
    audit.record(db, actor, action=f"learning.verification_{action}", category="learning",
                 summary=f"{'Confirmed' if data.decision == 'approve' else 'Did not confirm'} "
                         f"{a.employee.full_name}'s completion of {a.course.code}",
                 entity_type="course_assignment", entity_id=a.id,
                 details={"note": note, "completed_on": (a.completed_on or reported).isoformat()})
    _notify(db, actor, a.employee_id, title, note)
    db.commit()
    return a


def _can_cancel(a: CourseAssignment, permissions: frozenset[str], me: uuid.UUID | None) -> bool:
    if a.status not in OPEN:
        return False
    if MANAGE in permissions:
        return True
    if a.source == AssignmentSource.SELF:
        return a.employee_id == me
    return a.source == AssignmentSource.MANAGER and _manages(a.employee, me)


def cancel(db: Session, actor: Actor, permissions: frozenset[str], assignment_id: uuid.UUID,
           reason: str) -> CourseAssignment:
    _require_person(actor, "Withdrawing a course")
    a = get_assignment(db, actor, permissions, assignment_id, lock=True)
    me = my_employee_id(db, actor)
    if a.status not in OPEN:
        raise BusinessRuleError("Only open courses can be withdrawn")
    if not _can_cancel(a, permissions, me):
        raise PermissionDeniedError("Only whoever assigned this course, or HR, can withdraw it")
    a.status, a.cancelled_reason, a.cancelled_at = S.CANCELLED, reason.strip(), _now()
    audit.record(db, actor, action="learning.cancelled", category="learning",
                 summary=f"Withdrew {a.course.code} for {a.employee.full_name}",
                 entity_type="course_assignment", entity_id=a.id,
                 details={"reason": a.cancelled_reason})
    if a.employee_id != me:
        _notify(db, actor, a.employee_id, f"Course withdrawn: {a.course.title}", a.cancelled_reason)
    db.commit()
    return a


def record_completion(db: Session, actor: Actor, data: RecordCompletionInput) -> CourseAssignment:
    """HR records a completion that happened elsewhere. It counts as verified by them."""
    _require_person(actor, "Recording a completion")
    course = _course(db, actor, data.course_id)
    emp = db.scalar(select(Employee).where(Employee.id == data.employee_id,
                                           Employee.organisation_id == actor.organisation_id))
    if not emp:
        raise NotFoundError("Employee not found")
    me = my_employee_id(db, actor)
    if emp.id == me:
        raise PermissionDeniedError("You can't record your own completion; ask a colleague in HR")
    _check_completed_on(db, actor, emp, data.completed_on)
    a = _open_for(db, emp.id, course.id)
    if a is None:
        a = CourseAssignment(organisation_id=actor.organisation_id, employee_id=emp.id,
                             course_id=course.id, source=AssignmentSource.HR,
                             assigned_by_user_id=actor.id)
        db.add(a)
    now = _now()
    a.status, a.completed_on = S.COMPLETED, data.completed_on
    a.completion_note = data.note.strip()
    a.submitted_at, a.verified_at, a.verified_by_user_id = now, now, actor.id
    a.started_at = a.started_at or now
    a.expires_on = expiry_for(course, data.completed_on)
    db.flush()
    a.employee, a.course = emp, course
    audit.record(db, actor, action="learning.completion_recorded", category="learning",
                 summary=f"Recorded {emp.full_name} completing {course.code} {course.title}",
                 entity_type="course_assignment", entity_id=a.id,
                 details={"completed_on": data.completed_on.isoformat(), "note": a.completion_note,
                          "expires_on": a.expires_on.isoformat() if a.expires_on else None})
    _notify(db, actor, emp.id, f"Completion recorded: {course.title}")
    _emit_completed(db, actor, a)
    db.commit()
    return a


def list_assignments(db: Session, actor: Actor, permissions: frozenset[str], *, scope: str,
                     state: str | None = None, course_id: uuid.UUID | None = None,
                     employee_id: uuid.UUID | None = None, page: int = 1,
                     page_size: int = 50) -> tuple[list[CourseAssignment], int]:
    me = my_employee_id(db, actor)
    stmt = select(CourseAssignment).join(CourseAssignment.employee).where(
        CourseAssignment.organisation_id == actor.organisation_id)
    if scope == "mine":
        stmt = stmt.where(CourseAssignment.employee_id == me)
    elif scope == "team":
        stmt = stmt.where(Employee.manager_id == me)
    elif MANAGE not in permissions:
        raise PermissionDeniedError("Only HR can see everyone's learning")
    now = today(db, actor.organisation_id)
    if state == "open":
        stmt = stmt.where(CourseAssignment.status.in_(OPEN))
    elif state == "overdue":
        stmt = stmt.where(CourseAssignment.status.in_((S.ASSIGNED, S.IN_PROGRESS)),
                          CourseAssignment.due_date < now)
    elif state == "to_verify":
        stmt = stmt.where(CourseAssignment.status == S.AWAITING_VERIFICATION)
        if me:
            stmt = stmt.where(CourseAssignment.employee_id != me)
    elif state in ("completed", "cancelled"):
        stmt = stmt.where(CourseAssignment.status == state)
    if course_id:
        stmt = stmt.where(CourseAssignment.course_id == course_id)
    if employee_id:
        stmt = stmt.where(CourseAssignment.employee_id == employee_id)
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    order = (CourseAssignment.status.in_(OPEN).desc(), CourseAssignment.due_date.asc().nulls_last(),
             CourseAssignment.completed_on.desc().nulls_last(), CourseAssignment.created_at.desc())
    items = list(db.scalars(stmt.order_by(*order).offset((page - 1) * page_size).limit(page_size)))
    return items, total or 0


def assignment_extras(db: Session, actor: Actor, permissions: frozenset[str],
                      items: list[CourseAssignment]) -> dict[uuid.UUID, dict]:
    me = my_employee_id(db, actor)
    now = today(db, actor.organisation_id)
    uids = {u for a in items for u in (a.assigned_by_user_id, a.verified_by_user_id) if u}
    names = dict(db.execute(select(User.id, User.full_name).where(User.id.in_(uids))).all()) \
        if uids else {}
    return {a.id: {
        "assigned_by": names.get(a.assigned_by_user_id),
        "verified_by": names.get(a.verified_by_user_id),
        "overdue": a.status in (S.ASSIGNED, S.IN_PROGRESS)
        and bool(a.due_date and a.due_date < now),
        "expired": a.status == S.COMPLETED and bool(a.expires_on and a.expires_on < now),
        "can_progress": a.employee_id == me and a.status in (S.ASSIGNED, S.IN_PROGRESS),
        "can_verify": _can_verify(a, permissions, me),
        "can_cancel": _can_cancel(a, permissions, me),
    } for a in items}


# --- Compliance ----------------------------------------------------------------------------

def _audience(db: Session, actor: Actor, permissions: frozenset[str]) -> list[Employee]:
    stmt = select(Employee).where(Employee.organisation_id == actor.organisation_id,
                                  Employee.employment_status.in_(EXPECTED))
    if MANAGE not in permissions:
        me = my_employee_id(db, actor)
        if me is None:
            return []
        stmt = stmt.where(Employee.manager_id == me)
    return list(db.scalars(stmt.order_by(Employee.last_name, Employee.first_name)))


def _state_for(rows: list[CourseAssignment], now: date) -> dict | None:
    """None means compliant and not expiring soon. ``rows`` excludes cancellations."""
    valid = [a for a in rows if a.status == S.COMPLETED
             and (a.expires_on is None or a.expires_on >= now)]
    open_ = next((a for a in rows if a.status in OPEN), None)
    if valid:
        if any(a.expires_on is None for a in valid):
            return None
        best = max(valid, key=lambda a: a.expires_on)
        if best.expires_on > now + timedelta(days=EXPIRING_DAYS):
            return None
        if open_:  # a renewal is already under way
            return _open_state(open_, now)
        return {"state": "expiring", "expires_on": best.expires_on, "assignment_id": best.id}
    if open_:
        return _open_state(open_, now)
    done = [a for a in rows if a.status == S.COMPLETED]
    if done:
        last = max(done, key=lambda a: a.expires_on)
        return {"state": "expired", "expires_on": last.expires_on, "assignment_id": last.id}
    return {"state": "missing"}


def _open_state(a: CourseAssignment, now: date) -> dict:
    late = a.status != S.AWAITING_VERIFICATION and a.due_date is not None and a.due_date < now
    return {"state": "overdue" if late else "assigned", "due_date": a.due_date,
            "assignment_id": a.id}


def _course_compliance(db: Session, course: Course, people: list[Employee],
                       now: date) -> CourseCompliance:
    depts = {uuid.UUID(d) for d in course.mandatory_department_ids or []}
    audience = [e for e in people if not depts or e.department_id in depts]
    by_emp: dict[uuid.UUID, list[CourseAssignment]] = {e.id: [] for e in audience}
    if audience:
        for a in db.scalars(select(CourseAssignment).where(
                CourseAssignment.course_id == course.id,
                CourseAssignment.employee_id.in_(list(by_emp)),
                CourseAssignment.status != S.CANCELLED)):
            by_emp[a.employee_id].append(a)
    counts = dict.fromkeys(
        ("compliant", "expiring", "assigned", "overdue", "expired", "missing"), 0)
    items = []
    for e in audience:
        state = _state_for(by_emp[e.id], now)
        if state is None:
            counts["compliant"] += 1
            continue
        item = ComplianceItem(employee=EmployeeRef.model_validate(e), **state)
        counts[item.state] += 1
        items.append(item)
    rank = {"overdue": 0, "expired": 1, "missing": 2, "expiring": 3, "assigned": 4}
    items.sort(key=lambda i: (rank[i.state], i.employee.full_name))
    return CourseCompliance(course=CourseMini.model_validate(course), audience=len(audience),
                            counts=counts, items=items)


def compliance(db: Session, actor: Actor, permissions: frozenset[str]) -> ComplianceReport:
    now = today(db, actor.organisation_id)
    people = _audience(db, actor, permissions)
    courses = db.scalars(select(Course).where(Course.organisation_id == actor.organisation_id,
                                              Course.is_active, Course.mandatory)
                         .order_by(Course.title))
    return ComplianceReport(today=now, expiring_within_days=EXPIRING_DAYS,
                            courses=[_course_compliance(db, c, people, now) for c in courses])


def assign_mandatory(db: Session, actor: Actor, permissions: frozenset[str],
                     course_id: uuid.UUID) -> dict:
    """Assign a mandatory course to everyone in its audience who is missing it, whose
    completion has expired, or whose completion expires within 30 days."""
    course = _course(db, actor, course_id)
    if not course.mandatory or not course.is_active:
        raise BusinessRuleError("This course isn't an active mandatory course")
    now = today(db, actor.organisation_id)
    report = _course_compliance(db, course, _audience(db, actor, permissions), now)
    due: dict[uuid.UUID, date] = {}
    for i in report.items:
        if i.state in ("missing", "expired"):
            due[i.employee.id] = now + timedelta(days=course.due_days)
        elif i.state == "expiring":
            due[i.employee.id] = max(i.expires_on, now)
    if not due:
        return {"created": [], "skipped": []}
    return assign(db, actor, permissions,
                  AssignInput(course_id=course.id, employee_ids=list(due)), due_override=due)


# --- Summary -------------------------------------------------------------------------------

def summary(db: Session, actor: Actor, permissions: frozenset[str]) -> LearningSummary:
    now = today(db, actor.organisation_id)
    me = my_employee_id(db, actor)
    out = LearningSummary(today=now, linked=me is not None)
    if me:
        for a in db.scalars(select(CourseAssignment).where(CourseAssignment.employee_id == me,
                                                           CourseAssignment.status != S.CANCELLED)):
            if a.status in OPEN:
                out.open += 1
                out.awaiting_verification += a.status == S.AWAITING_VERIFICATION
                out.overdue += a.status != S.AWAITING_VERIFICATION and bool(
                    a.due_date and a.due_date < now)
            else:
                out.completed += 1
                out.expiring_soon += bool(a.expires_on and now <= a.expires_on
                                          <= now + timedelta(days=EXPIRING_DAYS))
    team = select(func.count()).select_from(CourseAssignment).join(CourseAssignment.employee)\
        .where(CourseAssignment.organisation_id == actor.organisation_id)
    if MANAGE not in permissions:
        if me is None:
            return out
        team = team.where(Employee.manager_id == me)
    elif me:
        team = team.where(CourseAssignment.employee_id != me)
    out.team_to_verify = db.scalar(
        team.where(CourseAssignment.status == S.AWAITING_VERIFICATION)) or 0
    out.team_overdue = db.scalar(team.where(
        CourseAssignment.status.in_((S.ASSIGNED, S.IN_PROGRESS)),
        CourseAssignment.due_date < now)) or 0
    return out
