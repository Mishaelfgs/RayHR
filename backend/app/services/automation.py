"""Automation Studio: managing workflows and watching their runs.

Validation is strict: a workflow can only use events, fields, recipients and roles from
the catalogue, and it is checked again in full on every save.
"""

import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.automation import catalogue as cat
from app.automation.engine import (
    _TOKEN,
    FINISHED,
    cancel_run,
    new_run,
    next_occurrence,
    now_utc,
    placeholders_in,
)
from app.core.config import get_settings
from app.core.errors import BusinessRuleError, ConflictError, NotFoundError
from app.models import (
    EmailMessage,
    Employee,
    ScheduledJobRun,
    User,
    WorkerHeartbeat,
    Workflow,
    WorkflowRun,
    WorkflowStepRun,
)
from app.models.enums import EmailStatus, JobRunStatus, WorkflowRunStatus, WorkflowTrigger
from app.schemas.automation import (
    AutomationSummary,
    Catalogue,
    EventInfo,
    FieldInfo,
    JobInfo,
    JobRunRead,
    Option,
    WorkflowInput,
)
from app.services import audit
from app.services import email as email_service
from app.services.attendance import org_tz
from app.services.audit import Actor


def _fields(d: dict[str, str]) -> list[FieldInfo]:
    return [FieldInfo(key=k, label=v) for k, v in d.items()]


def _opts(d: dict[str, str]) -> list[Option]:
    return [Option(key=k, label=v) for k, v in d.items()]


def catalogue() -> Catalogue:
    from app.core.permissions import ROLE_TEMPLATES
    return Catalogue(
        events=[EventInfo(key=e.key, label=e.label, description=e.description,
                          has_employee=e.has_employee, fields=_fields(e.fields))
                for e in cat.EVENTS.values()],
        common_fields=_fields(cat.COMMON_FIELDS), manual_fields=_fields(cat.MANUAL_FIELDS),
        step_types=_opts(cat.STEP_TYPES), recipients=_opts(cat.RECIPIENTS),
        roles=[Option(key=k, label=ROLE_TEMPLATES[k]["name"]) for k in cat.ROLE_KEYS],
        approvers=_opts(cat.APPROVERS), operators=_opts(cat.OPERATORS),
        templates=cat.TEMPLATES,
    )


# --- Validation ---------------------------------------------------------------------------

def _uses_employee(steps: list[dict], conditions: list[dict]) -> bool:
    for s in steps:
        if s["type"] == "notify" and any(r["kind"] in ("employee", "manager")
                                         for r in s["recipients"]):
            return True
        if s["type"] == "request_approval" and s["approver"] == "manager":
            return True
        texts = [s.get("title"), s.get("body"), s.get("description")]
        if any(p in cat.EMPLOYEE_FIELDS for t in texts for p in placeholders_in(t)):
            return True
        if s["type"] == "condition" and any(c["field"] in cat.EMPLOYEE_FIELDS
                                            for c in s["conditions"]):
            return True
    return any(c["field"] in cat.EMPLOYEE_FIELDS for c in conditions)


def needs_employee(wf: Workflow) -> bool:
    return wf.trigger_type == WorkflowTrigger.MANUAL and _uses_employee(wf.steps, wf.conditions)


def _validate(db: Session, org_id: uuid.UUID, data: WorkflowInput) -> None:
    t = data.trigger_type.value
    if data.trigger_type == WorkflowTrigger.EVENT:
        if data.trigger_event not in cat.EVENTS:
            raise BusinessRuleError("Choose an event from the list")
    elif data.trigger_event:
        raise BusinessRuleError("Only event-triggered workflows name an event")
    if (data.trigger_type == WorkflowTrigger.SCHEDULE) != (data.schedule is not None):
        raise BusinessRuleError("Scheduled workflows need a schedule, and only they have one")
    if data.conditions and data.trigger_type != WorkflowTrigger.EVENT:
        raise BusinessRuleError("Start conditions apply to event-triggered workflows; "
                                "use a condition step instead")
    allowed = cat.fields_for(t, data.trigger_event)
    about_employee = cat.has_employee(t, data.trigger_event)

    def check_fields(where: str, names: list[str]) -> None:
        unknown = [n for n in names if n not in allowed]
        if unknown:
            raise BusinessRuleError(f"{where}: {', '.join(unknown)} isn't available for this "
                                    "trigger")

    check_fields("Start conditions", [c.field for c in data.conditions])
    for i, step in enumerate(data.steps, start=1):
        where = f"Step {i}"
        s = step.model_dump()
        check_fields(where, [p for k in ("title", "body", "description")
                             for p in placeholders_in(s.get(k))])
        for k in ("title", "body", "description"):
            rest = _TOKEN.sub("", s.get(k) or "")
            if "{{" in rest or "}}" in rest:
                raise BusinessRuleError(f"{where}: a placeholder isn't closed; use {{{{field}}}}")
        if s["type"] == "condition":
            check_fields(where, [c["field"] for c in s["conditions"]])
        if s["type"] == "notify":
            for r in s["recipients"]:
                if r["kind"] in ("employee", "manager") and not about_employee:
                    raise BusinessRuleError(f"{where}: this trigger isn't about an employee, so "
                                            "choose a role or a person to notify")
                if r["kind"] == "role" and r["role"] not in cat.ROLE_KEYS:
                    raise BusinessRuleError(f"{where}: unknown role")
                if r["kind"] == "user" and not db.scalar(select(User.id).where(
                        User.id == r["user_id"], User.organisation_id == org_id,
                        User.is_active)):
                    raise BusinessRuleError(f"{where}: that person has no active account")
        if s["type"] == "request_approval" and s["approver"] == "manager" and \
                not about_employee:
            raise BusinessRuleError(f"{where}: this trigger isn't about an employee, so HR "
                                    "must approve")
    if data.steps[-1].type == "wait":
        raise BusinessRuleError("A workflow can't end with a wait")


# --- Workflows ----------------------------------------------------------------------------

def _get(db: Session, actor: Actor, workflow_id: uuid.UUID, *, lock: bool = False) -> Workflow:
    stmt = select(Workflow).where(Workflow.id == workflow_id,
                                  Workflow.organisation_id == actor.organisation_id)
    if lock:
        stmt = stmt.with_for_update(of=Workflow)
    wf = db.scalar(stmt)
    if not wf:
        raise NotFoundError("Workflow not found")
    return wf


def get_workflow(db: Session, actor: Actor, workflow_id: uuid.UUID) -> Workflow:
    return _get(db, actor, workflow_id)


def list_workflows(db: Session, actor: Actor) -> list[Workflow]:
    return list(db.scalars(select(Workflow).where(
        Workflow.organisation_id == actor.organisation_id)
        .order_by(Workflow.is_active.desc(), Workflow.name)).unique())


def workflow_extras(db: Session, wf: Workflow) -> dict:
    total = db.scalar(select(func.count()).where(WorkflowRun.workflow_id == wf.id)) or 0
    last = db.execute(select(WorkflowRun.created_at, WorkflowRun.status)
                      .where(WorkflowRun.workflow_id == wf.id)
                      .order_by(WorkflowRun.created_at.desc()).limit(1)).first()
    who = wf.updated_by or wf.created_by
    return {"runs_total": total, "last_run_at": last[0] if last else None,
            "last_run_status": last[1] if last else None,
            "updated_by_name": who.full_name if who else None,
            "needs_employee": needs_employee(wf), "can_delete": total == 0}


def _name_free(db: Session, actor: Actor, name: str, exclude: uuid.UUID | None = None) -> None:
    stmt = select(Workflow.id).where(Workflow.organisation_id == actor.organisation_id,
                                     func.lower(Workflow.name) == name.strip().lower())
    if exclude:
        stmt = stmt.where(Workflow.id != exclude)
    if db.scalar(stmt):
        raise ConflictError("A workflow with this name already exists")


def _apply(db: Session, wf: Workflow, data: WorkflowInput) -> None:
    wf.name = data.name.strip()
    wf.description = (data.description or "").strip() or None
    wf.trigger_type = data.trigger_type
    wf.trigger_event = data.trigger_event
    wf.schedule = data.schedule.model_dump() if data.schedule else None
    wf.conditions = [c.model_dump() for c in data.conditions]
    wf.steps = [s.model_dump(mode="json") for s in data.steps]
    wf.max_attempts = data.max_attempts
    _reschedule(db, wf)


def _reschedule(db: Session, wf: Workflow) -> None:
    wf.next_run_at = (next_occurrence(wf.schedule, org_tz(db, wf.organisation_id), now_utc())
                      if wf.is_active and wf.trigger_type == WorkflowTrigger.SCHEDULE else None)


def create_workflow(db: Session, actor: Actor, data: WorkflowInput) -> Workflow:
    _validate(db, actor.organisation_id, data)
    _name_free(db, actor, data.name)
    wf = Workflow(organisation_id=actor.organisation_id, is_active=False, version=1,
                  created_by_user_id=actor.id, updated_by_user_id=actor.id)
    _apply(db, wf, data)
    db.add(wf)
    db.flush()
    audit.record(db, actor, action="workflow.created", category="automation",
                 entity_type="workflow", entity_id=wf.id,
                 summary=f"Created workflow {wf.name} (switched off)")
    db.commit()
    return _get(db, actor, wf.id)


def update_workflow(db: Session, actor: Actor, workflow_id: uuid.UUID,
                    data: WorkflowInput) -> Workflow:
    wf = _get(db, actor, workflow_id, lock=True)
    _validate(db, actor.organisation_id, data)
    _name_free(db, actor, data.name, exclude=wf.id)
    _apply(db, wf, data)
    wf.version += 1
    wf.updated_by_user_id = actor.id
    audit.record(db, actor, action="workflow.updated", category="automation",
                 entity_type="workflow", entity_id=wf.id,
                 summary=f"Changed workflow {wf.name} (now version {wf.version}); runs already "
                         "in progress keep the version they started with")
    db.commit()
    return _get(db, actor, wf.id)


def set_active(db: Session, actor: Actor, workflow_id: uuid.UUID, active: bool) -> Workflow:
    wf = _get(db, actor, workflow_id, lock=True)
    if wf.is_active != active:
        wf.is_active = active
        wf.updated_by_user_id = actor.id
        _reschedule(db, wf)
        audit.record(db, actor, action="workflow.activated" if active else "workflow.deactivated",
                     category="automation", entity_type="workflow", entity_id=wf.id,
                     summary=f"Switched {'on' if active else 'off'} workflow {wf.name}")
        db.commit()
    return _get(db, actor, wf.id)


def delete_workflow(db: Session, actor: Actor, workflow_id: uuid.UUID) -> None:
    wf = _get(db, actor, workflow_id, lock=True)
    if db.scalar(select(func.count()).where(WorkflowRun.workflow_id == wf.id)):
        raise BusinessRuleError("This workflow has runs, so it's kept for the record. "
                                "Switch it off instead.")
    audit.record(db, actor, action="workflow.deleted", category="automation",
                 entity_type="workflow", entity_id=wf.id, summary=f"Deleted workflow {wf.name}")
    db.delete(wf)
    db.commit()


def run_now(db: Session, actor: Actor, workflow_id: uuid.UUID,
            employee_id: uuid.UUID | None) -> WorkflowRun:
    wf = _get(db, actor, workflow_id, lock=True)
    if wf.trigger_type != WorkflowTrigger.MANUAL:
        raise BusinessRuleError("Only workflows started by hand can be run from here")
    if not wf.is_active:
        raise BusinessRuleError("Switch the workflow on before running it")
    context: dict = {}
    if employee_id:
        emp = db.scalar(select(Employee).where(Employee.id == employee_id,
                                               Employee.organisation_id == actor.organisation_id))
        if not emp:
            raise NotFoundError("Employee not found")
        context = cat.employee_context(emp)
    elif needs_employee(wf):
        raise BusinessRuleError("This workflow is about an employee; choose one")
    run = new_run(db, wf, trigger=WorkflowTrigger.MANUAL, key=f"manual:{uuid.uuid4()}",
                  context=context, now=now_utc(), started_by=actor.id)
    audit.record(db, actor, action="workflow.run_started", category="automation",
                 entity_type="workflow_run", entity_id=run.id,
                 summary=f"Started {wf.name} by hand"
                         + (f" for {context['employee.full_name']}" if context else ""))
    db.commit()
    return get_run(db, actor, run.id)


# --- Runs ---------------------------------------------------------------------------------

def get_run(db: Session, actor: Actor, run_id: uuid.UUID, *, lock: bool = False) -> WorkflowRun:
    stmt = select(WorkflowRun).where(WorkflowRun.id == run_id,
                                     WorkflowRun.organisation_id == actor.organisation_id)
    if lock:
        stmt = stmt.with_for_update(of=WorkflowRun)
    run = db.scalar(stmt)
    if not run:
        raise NotFoundError("Run not found")
    return run


def list_runs(db: Session, actor: Actor, *, workflow_id: uuid.UUID | None,
              status: WorkflowRunStatus | None, page: int,
              page_size: int) -> tuple[list[WorkflowRun], int]:
    stmt = select(WorkflowRun).where(WorkflowRun.organisation_id == actor.organisation_id)
    if workflow_id:
        stmt = stmt.where(WorkflowRun.workflow_id == workflow_id)
    if status:
        stmt = stmt.where(WorkflowRun.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    stmt = stmt.order_by(WorkflowRun.created_at.desc()).offset((page - 1) * page_size) \
        .limit(page_size)
    return list(db.scalars(stmt).unique()), total


def run_extras(run: WorkflowRun) -> dict:
    return {"workflow_name": run.definition.get("name", run.workflow.name),
            "step_count": len(run.definition.get("steps", [])),
            "subject": run.context.get("employee.full_name") or run.context.get("document.title"),
            "started_by_name": run.started_by.full_name if run.started_by else None}


def step_runs(db: Session, run: WorkflowRun) -> list[WorkflowStepRun]:
    return list(db.scalars(select(WorkflowStepRun).where(WorkflowStepRun.run_id == run.id)
                           .order_by(WorkflowStepRun.started_at, WorkflowStepRun.step_index)))


def retry_run(db: Session, actor: Actor, run_id: uuid.UUID) -> WorkflowRun:
    run = get_run(db, actor, run_id, lock=True)
    if run.status != WorkflowRunStatus.FAILED:
        raise BusinessRuleError("Only failed runs can be retried")
    run.status = WorkflowRunStatus.QUEUED
    run.attempts = 0
    run.next_attempt_at = now_utc()
    run.finished_at = None
    run.outcome = None
    audit.record(db, actor, action="workflow.run_retried", category="automation",
                 entity_type="workflow_run", entity_id=run.id,
                 summary=f"Retried {run.definition['name']} from step {run.current_step + 1}")
    db.commit()
    return get_run(db, actor, run.id)


def cancel(db: Session, actor: Actor, run_id: uuid.UUID, reason: str) -> WorkflowRun:
    run = get_run(db, actor, run_id, lock=True)
    if run.status in FINISHED:
        raise BusinessRuleError(f"This run has already {run.status.value}")
    cancel_run(db, actor, run, reason.strip())
    audit.record(db, actor, action="workflow.run_cancelled", category="automation",
                 entity_type="workflow_run", entity_id=run.id,
                 summary=f"Cancelled a run of {run.definition['name']}: {reason.strip()}")
    db.commit()
    return get_run(db, actor, run.id)


def summary(db: Session, actor: Actor) -> AutomationSummary:
    org = actor.organisation_id
    now = now_utc()
    week = now - timedelta(days=7)

    def runs(*conds) -> int:  # noqa: ANN002
        return db.scalar(select(func.count()).where(WorkflowRun.organisation_id == org,
                                                    *conds)) or 0

    return AutomationSummary(
        active_workflows=db.scalar(select(func.count()).where(
            Workflow.organisation_id == org, Workflow.is_active)) or 0,
        runs_7d=runs(WorkflowRun.created_at >= week),
        completed_7d=runs(WorkflowRun.created_at >= week,
                          WorkflowRun.status == WorkflowRunStatus.COMPLETED),
        failed_7d=runs(WorkflowRun.created_at >= week,
                       WorkflowRun.status == WorkflowRunStatus.FAILED),
        waiting=runs(WorkflowRun.status == WorkflowRunStatus.WAITING),
        queued=runs(WorkflowRun.status == WorkflowRunStatus.QUEUED),
        next_scheduled_at=db.scalar(select(func.min(Workflow.next_run_at)).where(
            Workflow.organisation_id == org, Workflow.is_active)),
        stalled=runs(WorkflowRun.status.in_([WorkflowRunStatus.QUEUED,
                                             WorkflowRunStatus.WAITING]),
                     WorkflowRun.waiting_approval_id.is_(None),
                     WorkflowRun.next_attempt_at < now - timedelta(minutes=2)),
        # Heartbeats hold no organisation data, so every organisation sees them.
        worker_last_seen_at=db.scalar(select(func.max(WorkerHeartbeat.last_pass_at))),
        jobs_failed=db.scalar(select(func.count()).where(
            ScheduledJobRun.organisation_id == org,
            ScheduledJobRun.status == JobRunStatus.FAILED)) or 0,
        email_mode=get_settings().email_mode,
        emails_sent_7d=db.scalar(select(func.count()).where(
            EmailMessage.organisation_id == org, EmailMessage.created_at >= week,
            EmailMessage.status.in_([EmailStatus.SENT, EmailStatus.LOGGED]))) or 0,
        emails_failed_7d=email_service.failed_since(db, org, week),
    )


# --- Scheduled HR jobs --------------------------------------------------------------------

def list_jobs(db: Session, actor: Actor) -> list[JobInfo]:
    from app.automation.jobs import JOBS
    out = []
    for job in JOBS.values():
        last = db.scalar(select(ScheduledJobRun).where(
            ScheduledJobRun.organisation_id == actor.organisation_id,
            ScheduledJobRun.job_key == job.key,
        ).order_by(ScheduledJobRun.started_at.desc()).limit(1))
        out.append(JobInfo(key=job.key, label=job.label, description=job.description,
                           cadence=job.cadence,
                           last_run=JobRunRead.model_validate(last) if last else None))
    return out


def list_job_runs(db: Session, actor: Actor, *, job_key: str | None,
                  status: JobRunStatus | None, page: int,
                  page_size: int) -> tuple[list[ScheduledJobRun], int]:
    stmt = select(ScheduledJobRun).where(
        ScheduledJobRun.organisation_id == actor.organisation_id)
    if job_key:
        stmt = stmt.where(ScheduledJobRun.job_key == job_key)
    if status:
        stmt = stmt.where(ScheduledJobRun.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = list(db.scalars(stmt.order_by(ScheduledJobRun.started_at.desc())
                            .offset((page - 1) * page_size).limit(page_size)))
    return items, total


def retry_job_run(db: Session, actor: Actor, run_id: uuid.UUID) -> ScheduledJobRun:
    run = db.scalar(select(ScheduledJobRun).where(
        ScheduledJobRun.id == run_id,
        ScheduledJobRun.organisation_id == actor.organisation_id).with_for_update())
    if not run:
        raise NotFoundError("Job run not found")
    if run.status != JobRunStatus.FAILED:
        raise BusinessRuleError("Only failed job runs can be retried")
    run.attempts = 0
    run.next_attempt_at = now_utc()
    audit.record(db, actor, action="job.retried", category="automation",
                 entity_type="scheduled_job_run", entity_id=run.id,
                 summary=f"Retried scheduled job {run.job_key} for {run.period}")
    db.commit()
    db.refresh(run)
    return run
