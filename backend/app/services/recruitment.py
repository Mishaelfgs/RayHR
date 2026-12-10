"""Recruitment: requisition -> approval -> vacancy -> applications -> hire.

Guardrails:
  * A vacancy can only be opened for a requisition a person has approved.
  * Pipeline stages follow a fixed state machine (``TRANSITIONS``).
  * Rejecting a candidate and making a hire are human decisions: non-user actors
    (workflows, agents) are refused, a rejection needs a reason, and a hire needs
    ``recruitment.hire``. Nothing here auto-rejects candidates, even when a vacancy fills.
  * Every stage change and note is kept in ``application_events`` and the audit trail.
"""

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.approvals.service import cancel_approval, create_approval, register_decision_handler
from app.core.errors import BusinessRuleError, ConflictError, NotFoundError, PermissionDeniedError
from app.models import (
    Application,
    ApplicationEvent,
    Approval,
    Candidate,
    Department,
    Employee,
    JobRequisition,
    Organisation,
    Position,
    User,
    Vacancy,
)
from app.models.enums import (
    ActorType,
    ApplicationStage,
    ApprovalStatus,
    EmploymentStatus,
    RequisitionStatus,
    RiskLevel,
    VacancyStatus,
)
from app.schemas.people import EmployeeCreate
from app.schemas.recruitment import (
    ApplicationCreate,
    CandidateCreate,
    CandidateUpdate,
    HireRequest,
    RecruitmentSummary,
    RequisitionCreate,
    StageMove,
    VacancyCreate,
    VacancyUpdate,
)
from app.services import audit, notifications, people
from app.services.audit import Actor

REQUISITION_APPROVAL = "recruitment_requisition"
S = ApplicationStage
ACTIVE_STAGES = {S.APPLIED, S.SCREENING, S.INTERVIEW, S.OFFER}
CLOSED_STAGES = {S.REJECTED, S.WITHDRAWN}

# The only moves the pipeline allows. HIRED is reached only through ``hire``.
TRANSITIONS: dict[ApplicationStage, set[ApplicationStage]] = {
    S.APPLIED: {S.SCREENING, S.REJECTED, S.WITHDRAWN},
    S.SCREENING: {S.INTERVIEW, S.REJECTED, S.WITHDRAWN},
    S.INTERVIEW: {S.OFFER, S.SCREENING, S.REJECTED, S.WITHDRAWN},
    S.OFFER: {S.INTERVIEW, S.REJECTED, S.WITHDRAWN},
    S.REJECTED: {S.SCREENING},   # reopen a decision made in error (needs a note)
    S.WITHDRAWN: {S.SCREENING},  # candidate came back
    S.HIRED: set(),
}


def _require_person(actor: Actor, what: str) -> None:
    if actor.type != ActorType.USER:
        raise PermissionDeniedError(f"{what} is a human decision; automated actors cannot do it")


def _my_employee_id(db: Session, actor: Actor) -> uuid.UUID | None:
    return db.scalar(select(User.employee_id).where(User.id == actor.id))


# --- Scope -------------------------------------------------------------------------------

def requisition_scope(db: Session, actor: Actor, permissions: frozenset[str]):
    """None = everything (recruitment.manage); otherwise requisitions the caller raised or
    is the hiring manager for."""
    if "recruitment.manage" in permissions:
        return None
    me = _my_employee_id(db, actor)
    conds = [JobRequisition.requested_by_user_id == actor.id]
    if me:
        conds.append(JobRequisition.hiring_manager_id == me)
    return or_(*conds)


def _get_requisition(db: Session, actor: Actor, permissions: frozenset[str],
                     req_id: uuid.UUID, *, lock: bool = False) -> JobRequisition:
    stmt = select(JobRequisition).where(JobRequisition.id == req_id,
                                        JobRequisition.organisation_id == actor.organisation_id)
    scope = requisition_scope(db, actor, permissions)
    if scope is not None:
        stmt = stmt.where(scope)
    if lock:
        stmt = stmt.with_for_update(of=JobRequisition)
    req = db.scalar(stmt)
    if not req:
        raise NotFoundError("Requisition not found")
    return req


def get_vacancy(db: Session, actor: Actor, permissions: frozenset[str],
                vacancy_id: uuid.UUID) -> Vacancy:
    stmt = (select(Vacancy).join(JobRequisition, Vacancy.requisition_id == JobRequisition.id)
            .where(Vacancy.id == vacancy_id, Vacancy.organisation_id == actor.organisation_id))
    scope = requisition_scope(db, actor, permissions)
    if scope is not None:
        stmt = stmt.where(scope)
    vac = db.scalar(stmt)
    if not vac:
        raise NotFoundError("Vacancy not found")
    return vac


def get_application(db: Session, actor: Actor, permissions: frozenset[str],
                    app_id: uuid.UUID, *, lock: bool = False) -> Application:
    stmt = (select(Application)
            .join(Vacancy, Application.vacancy_id == Vacancy.id)
            .join(JobRequisition, Vacancy.requisition_id == JobRequisition.id)
            .where(Application.id == app_id,
                   Application.organisation_id == actor.organisation_id))
    scope = requisition_scope(db, actor, permissions)
    if scope is not None:
        stmt = stmt.where(scope)
    if lock:
        stmt = stmt.with_for_update(of=Application)
    app = db.scalar(stmt)
    if not app:
        raise NotFoundError("Application not found")
    return app


# --- Requisitions ------------------------------------------------------------------------

def _hired_count(db: Session, requisition_id: uuid.UUID) -> int:
    return db.scalar(
        select(func.count()).select_from(Application)
        .join(Vacancy, Application.vacancy_id == Vacancy.id)
        .where(Vacancy.requisition_id == requisition_id, Application.stage == S.HIRED)) or 0


def requisition_extras(db: Session, req: JobRequisition, actor: Actor,
                       permissions: frozenset[str]) -> dict:
    hired = _hired_count(db, req.id)
    vacancy_id = db.scalar(select(Vacancy.id).where(Vacancy.requisition_id == req.id))
    can_cancel = (req.status in (RequisitionStatus.PENDING_APPROVAL, RequisitionStatus.APPROVED)
                  and hired == 0
                  and ("recruitment.manage" in permissions or req.requested_by_user_id == actor.id))
    return {"hired": hired, "vacancy_id": vacancy_id, "can_cancel": can_cancel}


def _next_reference(db: Session, org_id: uuid.UUID) -> str:
    # Serialise reference allocation per organisation.
    db.execute(select(Organisation.id).where(Organisation.id == org_id).with_for_update())
    n = db.scalar(select(func.count()).select_from(JobRequisition)
                  .where(JobRequisition.organisation_id == org_id)) or 0
    return f"REQ-{n + 1:04d}"


def create_requisition(db: Session, actor: Actor, data: RequisitionCreate) -> JobRequisition:
    _require_person(actor, "Raising a requisition")
    org = actor.organisation_id
    for model, value, label in ((Department, data.department_id, "Department"),
                                (Position, data.position_id, "Position"),
                                (Employee, data.hiring_manager_id, "Hiring manager")):
        if value and not db.scalar(select(model.id).where(model.id == value,
                                                          model.organisation_id == org)):
            raise BusinessRuleError(f"{label} does not exist in this organisation")
    manager_id = data.hiring_manager_id or _my_employee_id(db, actor)
    if manager_id:
        status = db.scalar(select(Employee.employment_status).where(Employee.id == manager_id))
        if status == EmploymentStatus.TERMINATED:
            raise BusinessRuleError("The hiring manager has left the organisation")
    req = JobRequisition(
        organisation_id=org, reference=_next_reference(db, org),
        **data.model_dump(exclude={"hiring_manager_id"}), hiring_manager_id=manager_id,
        requested_by_user_id=actor.id, status=RequisitionStatus.PENDING_APPROVAL)
    db.add(req)
    db.flush()
    approval = create_approval(
        db, actor, approval_type=REQUISITION_APPROVAL,
        title=f"Requisition {req.reference}: {data.headcount} × {data.title}",
        description=data.justification, risk_level=RiskLevel.MEDIUM,
        subject_type="job_requisition", subject_id=req.id,
        payload={"headcount": data.headcount, "reference": req.reference},
        required_permission="approvals.decide",
    )
    req.approval_id = approval.id
    audit.record(db, actor, action="requisition.created", category="recruitment",
                 entity_type="job_requisition", entity_id=req.id,
                 summary=f"Requisition {req.reference} raised: {data.headcount} × {data.title}")
    db.commit()
    db.refresh(req)
    return req


@register_decision_handler(REQUISITION_APPROVAL)
def _apply_requisition_decision(db: Session, approval: Approval, actor: Actor) -> None:
    if approval.subject_type != "job_requisition" or not approval.subject_id:
        return  # legacy/demo approvals without a requisition record: nothing to apply
    req = db.scalar(select(JobRequisition).where(JobRequisition.id == approval.subject_id)
                    .with_for_update(of=JobRequisition))
    if not req or req.status != RequisitionStatus.PENDING_APPROVAL:
        raise BusinessRuleError("This requisition is no longer awaiting approval")
    if approval.status == ApprovalStatus.APPROVED:
        req.status = RequisitionStatus.APPROVED
    else:
        req.status = RequisitionStatus.REJECTED
    req.decision_note = approval.decision_note


def list_requisitions(db: Session, actor: Actor, permissions: frozenset[str], *,
                      status: RequisitionStatus | None, page: int, page_size: int):
    stmt = select(JobRequisition).where(JobRequisition.organisation_id == actor.organisation_id)
    scope = requisition_scope(db, actor, permissions)
    if scope is not None:
        stmt = stmt.where(scope)
    if status:
        stmt = stmt.where(JobRequisition.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    stmt = (stmt.order_by(JobRequisition.created_at.desc())
            .offset((page - 1) * page_size).limit(page_size))
    return list(db.scalars(stmt).unique()), total


def get_requisition(db: Session, actor: Actor, permissions: frozenset[str],
                    req_id: uuid.UUID) -> JobRequisition:
    return _get_requisition(db, actor, permissions, req_id)


def cancel_requisition(db: Session, actor: Actor, permissions: frozenset[str],
                       req_id: uuid.UUID, reason: str) -> JobRequisition:
    _require_person(actor, "Cancelling a requisition")
    req = _get_requisition(db, actor, permissions, req_id, lock=True)
    if not requisition_extras(db, req, actor, permissions)["can_cancel"]:
        raise BusinessRuleError("This requisition can no longer be cancelled")
    req.status = RequisitionStatus.CANCELLED
    req.decision_note = reason
    if req.approval_id:
        approval = db.get(Approval, req.approval_id)
        if approval:
            cancel_approval(db, actor, approval, "Requisition cancelled")
    vacancy = db.scalar(select(Vacancy).where(Vacancy.requisition_id == req.id))
    if vacancy and vacancy.status != VacancyStatus.CLOSED:
        vacancy.status = VacancyStatus.CLOSED
        vacancy.closed_at = datetime.now(UTC)
    audit.record(db, actor, action="requisition.cancelled", category="recruitment",
                 entity_type="job_requisition", entity_id=req.id,
                 summary=f"Requisition {req.reference} cancelled", details={"reason": reason})
    db.commit()
    db.refresh(req)
    return req


# --- Vacancies ---------------------------------------------------------------------------

def vacancy_extras(db: Session, vac: Vacancy, permissions: frozenset[str]) -> dict:
    rows = db.execute(select(Application.stage, func.count()).where(
        Application.vacancy_id == vac.id).group_by(Application.stage)).all()
    counts = {stage.value: n for stage, n in rows}
    return {"stage_counts": counts, "hired": counts.get(S.HIRED.value, 0),
            "can_manage": "recruitment.manage" in permissions}


def list_vacancies(db: Session, actor: Actor, permissions: frozenset[str], *,
                   status: VacancyStatus | None):
    stmt = (select(Vacancy).join(JobRequisition, Vacancy.requisition_id == JobRequisition.id)
            .where(Vacancy.organisation_id == actor.organisation_id))
    scope = requisition_scope(db, actor, permissions)
    if scope is not None:
        stmt = stmt.where(scope)
    if status:
        stmt = stmt.where(Vacancy.status == status)
    return list(db.scalars(stmt.order_by(Vacancy.created_at.desc())).unique())


def create_vacancy(db: Session, actor: Actor, permissions: frozenset[str],
                   data: VacancyCreate) -> Vacancy:
    req = _get_requisition(db, actor, permissions, data.requisition_id, lock=True)
    if req.status != RequisitionStatus.APPROVED:
        raise BusinessRuleError("A vacancy can only be created for an approved requisition")
    vac = Vacancy(organisation_id=actor.organisation_id, requisition_id=req.id,
                  title=data.title or req.title, description=data.description,
                  requirements=data.requirements, location=data.location or req.location,
                  closes_on=data.closes_on, status=VacancyStatus.DRAFT)
    db.add(vac)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("This requisition already has a vacancy") from exc
    audit.record(db, actor, action="vacancy.created", category="recruitment",
                 entity_type="vacancy", entity_id=vac.id,
                 summary=f"Vacancy drafted: {vac.title} ({req.reference})")
    db.commit()
    db.refresh(vac)
    return vac


def update_vacancy(db: Session, actor: Actor, permissions: frozenset[str],
                   vacancy_id: uuid.UUID, data: VacancyUpdate) -> Vacancy:
    vac = get_vacancy(db, actor, permissions, vacancy_id)
    if vac.status == VacancyStatus.CLOSED:
        raise BusinessRuleError("Closed vacancies cannot be edited")
    changes = data.model_dump(exclude_unset=True)
    for required in ("title", "description"):
        if required in changes and changes[required] is None:
            raise BusinessRuleError(f"{required} cannot be cleared")
    for k, v in changes.items():
        setattr(vac, k, v)
    audit.record(db, actor, action="vacancy.updated", category="recruitment",
                 entity_type="vacancy", entity_id=vac.id, summary=f"Vacancy edited: {vac.title}",
                 details={"fields": sorted(changes)})
    db.commit()
    db.refresh(vac)
    return vac


def change_vacancy_status(db: Session, actor: Actor, permissions: frozenset[str],
                          vacancy_id: uuid.UUID, action: str) -> Vacancy:
    vac = get_vacancy(db, actor, permissions, vacancy_id)
    req = vac.requisition
    if action == "open":
        if req.status != RequisitionStatus.APPROVED:
            raise BusinessRuleError(f"The requisition is {req.status.value.replace('_', ' ')}")
        if vac.status == VacancyStatus.OPEN:
            raise BusinessRuleError("The vacancy is already open")
        vac.status = VacancyStatus.OPEN
        vac.opened_at = vac.opened_at or datetime.now(UTC)
        vac.closed_at = None
    else:
        if vac.status == VacancyStatus.CLOSED:
            raise BusinessRuleError("The vacancy is already closed")
        vac.status = VacancyStatus.CLOSED
        vac.closed_at = datetime.now(UTC)
    audit.record(db, actor, action=f"vacancy.{'opened' if action == 'open' else 'closed'}",
                 category="recruitment", entity_type="vacancy", entity_id=vac.id,
                 summary=f"Vacancy {'opened' if action == 'open' else 'closed'}: {vac.title}")
    db.commit()
    db.refresh(vac)
    return vac


# --- Candidates --------------------------------------------------------------------------

def list_candidates(db: Session, org_id: uuid.UUID, *, q: str | None, page: int,
                    page_size: int):
    stmt = select(Candidate).where(Candidate.organisation_id == org_id)
    for term in (q or "").lower().split()[:6]:
        like = f"%{people.like_escape(term)}%"
        stmt = stmt.where(or_(*(func.lower(c).like(like, escape="\\") for c in (
            Candidate.first_name, Candidate.last_name, Candidate.email, Candidate.location))))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    stmt = (stmt.order_by(Candidate.created_at.desc())
            .offset((page - 1) * page_size).limit(page_size))
    return list(db.scalars(stmt)), total


def _new_candidate(db: Session, actor: Actor, data: CandidateCreate) -> Candidate:
    email = str(data.email).lower()
    if db.scalar(select(Candidate.id).where(Candidate.organisation_id == actor.organisation_id,
                                            Candidate.email == email)):
        raise ConflictError("A candidate with this email already exists")
    cand = Candidate(organisation_id=actor.organisation_id,
                     **{**data.model_dump(), "email": email})
    db.add(cand)
    try:
        db.flush()
    except IntegrityError as exc:  # concurrent insert; the unique constraint is the backstop
        db.rollback()
        raise ConflictError("A candidate with this email already exists") from exc
    audit.record(db, actor, action="candidate.created", category="recruitment",
                 entity_type="candidate", entity_id=cand.id,
                 summary=f"Candidate added: {cand.full_name}")
    return cand


def create_candidate(db: Session, actor: Actor, data: CandidateCreate) -> Candidate:
    cand = _new_candidate(db, actor, data)
    db.commit()
    db.refresh(cand)
    return cand


def get_candidate(db: Session, org_id: uuid.UUID, cand_id: uuid.UUID) -> Candidate:
    cand = db.scalar(select(Candidate).where(Candidate.id == cand_id,
                                             Candidate.organisation_id == org_id))
    if not cand:
        raise NotFoundError("Candidate not found")
    return cand


def candidate_applications(db: Session, cand_id: uuid.UUID) -> list[Application]:
    return list(db.scalars(select(Application).where(Application.candidate_id == cand_id)
                           .order_by(Application.created_at.desc())).unique())


def update_candidate(db: Session, actor: Actor, cand_id: uuid.UUID,
                     data: CandidateUpdate) -> Candidate:
    cand = get_candidate(db, actor.organisation_id, cand_id)
    changes = data.model_dump(exclude_unset=True)
    for required in ("first_name", "last_name", "email", "source"):
        if required in changes and changes[required] is None:
            raise BusinessRuleError(f"{required} cannot be cleared")
    if "email" in changes:
        changes["email"] = str(changes["email"]).lower()
    for k, v in changes.items():
        setattr(cand, k, v)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("A candidate with this email already exists") from exc
    audit.record(db, actor, action="candidate.updated", category="recruitment",
                 entity_type="candidate", entity_id=cand.id,
                 summary=f"Candidate updated: {cand.full_name}",
                 details={"fields": sorted(changes)})
    db.commit()
    db.refresh(cand)
    return cand


# --- Applications ------------------------------------------------------------------------

def _event(db: Session, actor: Actor, app: Application, kind: str, *,
           from_stage: str | None = None, to_stage: str | None = None,
           note: str | None = None, details: dict | None = None) -> None:
    db.add(ApplicationEvent(
        organisation_id=app.organisation_id, application_id=app.id, kind=kind,
        from_stage=from_stage, to_stage=to_stage, note=note, details=details or {},
        recorded_by_label=actor.label,
        recorded_by_user_id=actor.id if actor.type == ActorType.USER else None))


def application_extras(db: Session, app: Application, permissions: frozenset[str]) -> dict:
    if "recruitment.manage" not in permissions:
        return {"allowed_moves": [], "can_hire": False}
    moves = set(TRANSITIONS[app.stage])
    if app.vacancy.status != VacancyStatus.OPEN:
        # A closed vacancy only allows closing out the remaining applications.
        moves &= CLOSED_STAGES
    can_hire = ("recruitment.hire" in permissions and app.stage == S.OFFER
                and app.vacancy.requisition.status == RequisitionStatus.APPROVED
                and _hired_count(db, app.vacancy.requisition_id)
                < app.vacancy.requisition.headcount)
    order = list(ApplicationStage)
    return {"allowed_moves": sorted(moves, key=order.index), "can_hire": can_hire}


def list_applications(db: Session, actor: Actor, permissions: frozenset[str],
                      vacancy_id: uuid.UUID) -> list[Application]:
    get_vacancy(db, actor, permissions, vacancy_id)  # scope check
    return list(db.scalars(select(Application).where(Application.vacancy_id == vacancy_id)
                           .order_by(Application.stage_changed_at.desc())).unique())


def add_application(db: Session, actor: Actor, permissions: frozenset[str],
                    vacancy_id: uuid.UUID, data: ApplicationCreate) -> Application:
    vac = get_vacancy(db, actor, permissions, vacancy_id)
    if vac.status != VacancyStatus.OPEN:
        raise BusinessRuleError("Applications can only be added to an open vacancy")
    if data.candidate_id:
        cand = get_candidate(db, actor.organisation_id, data.candidate_id)
    else:
        cand = _new_candidate(db, actor, data.candidate)
    duplicate = ConflictError(f"{cand.full_name} has already applied for this vacancy")
    if db.scalar(select(Application.id).where(Application.vacancy_id == vac.id,
                                              Application.candidate_id == cand.id)):
        raise duplicate
    app = Application(organisation_id=actor.organisation_id, vacancy_id=vac.id,
                      candidate_id=cand.id, stage=S.APPLIED)
    db.add(app)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise duplicate from exc
    _event(db, actor, app, "stage_change", to_stage=S.APPLIED.value, note=data.note)
    audit.record(db, actor, action="application.created", category="recruitment",
                 entity_type="application", entity_id=app.id,
                 summary=f"{cand.full_name} applied for {vac.title}")
    db.commit()
    db.refresh(app)
    return app


def move_application(db: Session, actor: Actor, permissions: frozenset[str],
                     app_id: uuid.UUID, data: StageMove) -> Application:
    _require_person(actor, "Moving a candidate through the pipeline")
    app = get_application(db, actor, permissions, app_id, lock=True)
    allowed = application_extras(db, app, permissions)["allowed_moves"]
    if data.to_stage not in TRANSITIONS[app.stage]:
        raise BusinessRuleError(
            f"Cannot move from {app.stage.value} to {data.to_stage.value}")
    if data.to_stage not in allowed:
        raise BusinessRuleError("The vacancy is closed; applications can only be closed out")
    if app.stage in CLOSED_STAGES and not (data.note and data.note.strip()):
        raise BusinessRuleError("Explain why this application is being reopened")
    previous = app.stage
    app.stage = data.to_stage
    app.stage_changed_at = datetime.now(UTC)
    app.rejection_reason = data.note.strip() if data.to_stage == S.REJECTED else None
    _event(db, actor, app, "stage_change", from_stage=previous.value,
           to_stage=data.to_stage.value, note=data.note)
    audit.record(db, actor, action="application.stage_changed", category="recruitment",
                 entity_type="application", entity_id=app.id,
                 summary=f"{app.candidate.full_name}: {previous.value} → {data.to_stage.value}"
                         f" ({app.vacancy.title})")
    db.commit()
    db.refresh(app)
    return app


def add_note(db: Session, actor: Actor, permissions: frozenset[str], app_id: uuid.UUID,
             note: str) -> None:
    app = get_application(db, actor, permissions, app_id)
    _event(db, actor, app, "note", note=note)
    audit.record(db, actor, action="application.note_added", category="recruitment",
                 entity_type="application", entity_id=app.id,
                 summary=f"Note added for {app.candidate.full_name} ({app.vacancy.title})")
    db.commit()


def application_events(db: Session, actor: Actor, permissions: frozenset[str],
                       app_id: uuid.UUID) -> list[ApplicationEvent]:
    get_application(db, actor, permissions, app_id)
    return list(db.scalars(select(ApplicationEvent)
                           .where(ApplicationEvent.application_id == app_id)
                           .order_by(ApplicationEvent.recorded_at.desc())))


def hire(db: Session, actor: Actor, permissions: frozenset[str], app_id: uuid.UUID,
         data: HireRequest) -> Application:
    """Final, human hiring decision: records the hire and creates the employee record
    (status onboarding) in one transaction."""
    _require_person(actor, "Hiring")
    if "recruitment.hire" not in permissions:
        raise PermissionDeniedError("Missing permission: recruitment.hire")
    app = get_application(db, actor, permissions, app_id, lock=True)
    req = db.scalar(select(JobRequisition).where(JobRequisition.id == app.vacancy.requisition_id)
                    .with_for_update(of=JobRequisition))
    if app.stage != S.OFFER:
        raise BusinessRuleError("Only a candidate at the offer stage can be hired")
    if req.status != RequisitionStatus.APPROVED:
        raise BusinessRuleError(f"The requisition is {req.status.value.replace('_', ' ')}")
    hired = _hired_count(db, req.id)
    if hired >= req.headcount:
        raise BusinessRuleError("All approved positions on this requisition are filled")
    cand = app.candidate
    emp = people.create_employee(db, actor, EmployeeCreate(
        employee_number=data.employee_number, first_name=cand.first_name,
        last_name=cand.last_name, work_email=data.work_email,
        job_title=data.job_title or req.title, department_id=req.department_id,
        position_id=req.position_id, manager_id=req.hiring_manager_id,
        employment_status=EmploymentStatus.ONBOARDING, employment_type=req.employment_type,
        hire_date=data.hire_date, work_location=app.vacancy.location or req.location,
        personal_email=cand.email, phone=cand.phone,
    ), commit=False)
    previous = app.stage
    app.stage = S.HIRED
    app.stage_changed_at = datetime.now(UTC)
    app.employee_id = emp.id
    _event(db, actor, app, "stage_change", from_stage=previous.value, to_stage=S.HIRED.value,
           note=data.note, details={"employee_id": str(emp.id)})
    filled = hired + 1 >= req.headcount
    if filled:
        req.status = RequisitionStatus.FILLED
        vac = app.vacancy
        if vac.status != VacancyStatus.CLOSED:
            vac.status = VacancyStatus.CLOSED
            vac.closed_at = datetime.now(UTC)
    audit.record(db, actor, action="application.hired", category="recruitment",
                 entity_type="application", entity_id=app.id,
                 summary=f"Hired {cand.full_name} as {emp.job_title} ({req.reference})"
                         + ("; requisition filled" if filled else ""),
                 details={"employee_id": str(emp.id), "start_date": data.hire_date.isoformat()})
    if req.requested_by_user_id and req.requested_by_user_id != actor.id:
        notifications.notify(
            db, organisation_id=actor.organisation_id, user_id=req.requested_by_user_id,
            category="recruitment", title=f"Hire confirmed: {cand.full_name}",
            body=f"{cand.full_name} starts on {data.hire_date:%d %b %Y} as {emp.job_title}.",
            link=f"/people/{emp.id}")
    db.commit()
    db.refresh(app)
    return app


def summary(db: Session, actor: Actor, permissions: frozenset[str]) -> RecruitmentSummary:
    org = actor.organisation_id
    scope = requisition_scope(db, actor, permissions)

    def scoped(stmt):
        return stmt.where(scope) if scope is not None else stmt

    def count(stmt) -> int:
        return db.scalar(select(func.count()).select_from(stmt.subquery())) or 0

    apps = (select(Application.id, Application.stage, Application.stage_changed_at)
            .join(Vacancy, Application.vacancy_id == Vacancy.id)
            .join(JobRequisition, Vacancy.requisition_id == JobRequisition.id)
            .where(Application.organisation_id == org))
    year_start = datetime(date.today().year, 1, 1, tzinfo=UTC)
    return RecruitmentSummary(
        pending_requisitions=count(scoped(select(JobRequisition.id).where(
            JobRequisition.organisation_id == org,
            JobRequisition.status == RequisitionStatus.PENDING_APPROVAL))),
        open_vacancies=count(scoped(
            select(Vacancy.id).join(JobRequisition, Vacancy.requisition_id == JobRequisition.id)
            .where(Vacancy.organisation_id == org, Vacancy.status == VacancyStatus.OPEN))),
        active_applications=count(scoped(apps.where(Application.stage.in_(ACTIVE_STAGES)))),
        offers_out=count(scoped(apps.where(Application.stage == S.OFFER))),
        hires_this_year=count(scoped(apps.where(Application.stage == S.HIRED,
                                                Application.stage_changed_at >= year_start))),
    )
