"""The workflow engine: turns events and schedules into runs and executes their steps.

Durability comes from Postgres:

* Events come from a transactional outbox (``workflow_events``) and each one starts at most
  one run per workflow (unique idempotency key).
* A worker claims due runs with ``FOR UPDATE SKIP LOCKED`` and a short lease, so several
  workers can run side by side and a crashed worker's runs are picked up again when the
  lease expires.
* Each step, its record and the run's progress commit together inside a savepoint, so a
  step either happened once or not at all. A failing step is retried with back-off up to
  the workflow's attempt limit; then the run fails and its owner is told.
* Waits and approvals park the run; it resumes when the time comes or a person decides.

Steps can only notify, ask a person to approve, wait or check conditions. They never
change HR records or decide approvals.
"""

import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.approvals.service import cancel_approval, create_approval, register_decision_handler
from app.automation import jobs
from app.automation.catalogue import fmt_date
from app.core.tracing import tracer
from app.database.session import SessionLocal, system_session
from app.models import (
    Approval,
    Organisation,
    Role,
    User,
    Workflow,
    WorkflowEvent,
    WorkflowRun,
    WorkflowStepRun,
    user_roles,
)
from app.models.enums import (
    ActorType,
    ApprovalStatus,
    NotificationSeverity,
    RiskLevel,
    WorkflowRunStatus,
    WorkflowStepStatus,
    WorkflowTrigger,
)
from app.services import audit, knowledge, notifications, reports
from app.services import email as email_service
from app.services.attendance import org_tz
from app.services.audit import Actor

log = logging.getLogger("rayhr.automation")

WORKFLOW_APPROVAL = "workflow.step"
LEASE = timedelta(minutes=5)
BACKOFF = [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15),
           timedelta(hours=1)]
FINISHED = (WorkflowRunStatus.COMPLETED, WorkflowRunStatus.STOPPED, WorkflowRunStatus.FAILED,
            WorkflowRunStatus.CANCELLED)
_TOKEN = re.compile(r"\{\{\s*([A-Za-z_.]+)\s*\}\}")


def now_utc() -> datetime:
    return datetime.now(UTC)


def workflow_actor(run_or_wf: WorkflowRun | Workflow) -> Actor:
    wf = run_or_wf.workflow if isinstance(run_or_wf, WorkflowRun) else run_or_wf
    return Actor(ActorType.WORKFLOW, wf.id, f"Workflow: {wf.name}"[:200], wf.organisation_id)


# --- Templates and conditions -------------------------------------------------------------

def placeholders_in(textval: str | None) -> list[str]:
    return list(dict.fromkeys(_TOKEN.findall(textval or "")))


def render(template: str | None, values: dict) -> str:
    """Fill {{field}} from the run's values. Values are plain text; nothing is evaluated."""
    if not template:
        return ""
    return _TOKEN.sub(lambda m: str(values.get(m.group(1)) or "(not set)"), template)


def condition_holds(cond: dict, values: dict) -> bool:
    actual = str(values.get(cond["field"]) or "").strip().lower()
    expected = str(cond.get("value") or "").strip().lower()
    match cond["op"]:
        case "equals":
            return actual == expected
        case "not_equals":
            return actual != expected
        case "contains":
            return expected in actual
        case "is_empty":
            return actual == ""
        case "is_not_empty":
            return actual != ""
    return False


def conditions_hold(conds: list[dict], values: dict, match: str = "all") -> bool:
    if not conds:
        return True
    results = [condition_holds(c, values) for c in conds]
    return all(results) if match == "all" else any(results)


def _values(db: Session, run: WorkflowRun, now: datetime) -> dict:
    tz = org_tz(db, run.organisation_id)
    org = db.scalar(select(Organisation.name).where(Organisation.id == run.organisation_id))
    return run.context | {"organisation.name": org, "today": fmt_date(now.astimezone(tz).date())}


# --- Schedules ----------------------------------------------------------------------------

def next_occurrence(schedule: dict, tz: ZoneInfo, after: datetime) -> datetime:
    """The first scheduled moment strictly after ``after``, in UTC."""
    hh, mm = (int(x) for x in schedule["time"].split(":"))
    start = after.astimezone(tz).date()
    for i in range(0, 400):
        d = start + timedelta(days=i)
        if schedule["frequency"] == "weekly" and d.weekday() != schedule["weekday"]:
            continue
        if schedule["frequency"] == "monthly" and d.day != schedule["day"]:
            continue
        moment = datetime.combine(d, time(hh, mm), tzinfo=tz)
        if moment > after:
            return moment.astimezone(UTC)
    raise ValueError("Schedule never occurs")  # unreachable for validated schedules


# --- Starting runs ------------------------------------------------------------------------

def snapshot(wf: Workflow) -> dict:
    return {"name": wf.name, "trigger_type": wf.trigger_type.value,
            "trigger_event": wf.trigger_event, "steps": wf.steps,
            "max_attempts": wf.max_attempts}


def new_run(db: Session, wf: Workflow, *, trigger: WorkflowTrigger, key: str, context: dict,
            now: datetime, event_id: uuid.UUID | None = None,
            started_by: uuid.UUID | None = None) -> WorkflowRun | None:
    """Create a queued run unless one already exists for this key."""
    exists_ = db.scalar(select(WorkflowRun.id).where(WorkflowRun.workflow_id == wf.id,
                                                     WorkflowRun.idempotency_key == key))
    if exists_:
        return None
    run = WorkflowRun(
        organisation_id=wf.organisation_id, workflow_id=wf.id, workflow_version=wf.version,
        definition=snapshot(wf), trigger=trigger, idempotency_key=key, event_id=event_id,
        context=context, status=WorkflowRunStatus.QUEUED, next_attempt_at=now,
        started_by_user_id=started_by,
    )
    db.add(run)
    db.flush()
    run.workflow = wf
    return run


def dispatch_events(now: datetime, limit: int = 100) -> int:
    """Turn outbox events into runs of the workflows listening for them."""
    started = 0
    with system_session() as db:
        events = list(db.scalars(
            select(WorkflowEvent).where(WorkflowEvent.processed_at.is_(None))
            .order_by(WorkflowEvent.occurred_at).limit(limit)
            .with_for_update(skip_locked=True)))
        for ev in events:
            workflows = db.scalars(select(Workflow).where(
                Workflow.organisation_id == ev.organisation_id, Workflow.is_active,
                Workflow.trigger_type == WorkflowTrigger.EVENT,
                Workflow.trigger_event == ev.event_type))
            for wf in workflows:
                if not conditions_hold(wf.conditions, ev.context):
                    continue
                if new_run(db, wf, trigger=WorkflowTrigger.EVENT, key=f"event:{ev.id}",
                           context=ev.context, now=now, event_id=ev.id):
                    ev.runs_started += 1
                    started += 1
            ev.processed_at = now
        db.commit()
    return started


def schedule_due(now: datetime, limit: int = 100) -> int:
    started = 0
    with system_session() as db:
        due = list(db.scalars(
            select(Workflow).where(Workflow.is_active,
                                   Workflow.trigger_type == WorkflowTrigger.SCHEDULE,
                                   Workflow.next_run_at <= now)
            .limit(limit).with_for_update(of=Workflow, skip_locked=True)))
        for wf in due:
            slot = wf.next_run_at
            if new_run(db, wf, trigger=WorkflowTrigger.SCHEDULE,
                       key=f"schedule:{slot.isoformat()}", context={}, now=now):
                started += 1
            # A worker that was down for a while starts one run, not one per missed slot.
            wf.next_run_at = next_occurrence(wf.schedule, org_tz(db, wf.organisation_id),
                                             max(now, slot))
        db.commit()
    return started


# --- Executing runs -----------------------------------------------------------------------

class StepError(Exception):
    """A failure that retrying won't fix (e.g. the person no longer exists)."""


@dataclass
class Done:
    summary: str
    output: dict = field(default_factory=dict)


@dataclass
class Park:
    summary: str
    until: datetime | None = None
    approval_id: uuid.UUID | None = None
    output: dict = field(default_factory=dict)
    advance: bool = True  # resume at the next step (False: the decision moves it on)


@dataclass
class Stop:
    summary: str
    output: dict = field(default_factory=dict)


def _users_with_role(db: Session, org_id: uuid.UUID, role_key: str) -> list[User]:
    return list(db.scalars(
        select(User).join(user_roles, user_roles.c.user_id == User.id)
        .join(Role, Role.id == user_roles.c.role_id)
        .where(Role.organisation_id == org_id, Role.key == role_key, User.is_active)))


def _user_for_employee(db: Session, org_id: uuid.UUID, employee_id: str | None) -> User | None:
    if not employee_id:
        return None
    return db.scalar(select(User).where(User.organisation_id == org_id, User.is_active,
                                        User.employee_id == uuid.UUID(employee_id)))


def _recipients(db: Session, run: WorkflowRun, recipients: list[dict]) -> tuple[list[User],
                                                                                 list[str]]:
    users: dict[uuid.UUID, User] = {}
    gaps: list[str] = []
    org = run.organisation_id
    for r in recipients:
        match r["kind"]:
            case "employee":
                u = _user_for_employee(db, org, run.context.get("_employee_id"))
                found = [u] if u else []
                if not u:
                    gaps.append("the employee has no RayHR account")
            case "manager":
                u = _user_for_employee(db, org, run.context.get("_manager_employee_id"))
                found = [u] if u else []
                if not u:
                    gaps.append("there is no line manager with a RayHR account")
            case "role":
                found = _users_with_role(db, org, r["role"])
                if not found:
                    gaps.append(f"no one has the {r['role'].replace('_', ' ')} role")
            case "user":
                u = db.scalar(select(User).where(User.id == uuid.UUID(str(r["user_id"])),
                                                 User.organisation_id == org, User.is_active))
                found = [u] if u else []
                if not u:
                    gaps.append("a chosen person's account is no longer active")
            case _:
                raise StepError(f"Unknown recipient {r['kind']}")
        for u in found:
            users[u.id] = u
    return list(users.values()), gaps


def _step_notify(db: Session, run: WorkflowRun, step: dict, values: dict) -> Done:
    users, gaps = _recipients(db, run, step["recipients"])
    title = render(step["title"], values)[:200]
    for u in users:
        notifications.notify(db, organisation_id=run.organisation_id, user_id=u.id,
                             category="workflow", title=title,
                             body=render(step.get("body"), values) or None,
                             link=step.get("link") or None, email=bool(step.get("email")))
    note = f" ({'; '.join(gaps)})" if gaps else ""
    if not users:
        return Done(f"No one to notify{note}", {"recipients": 0})
    names = ", ".join(sorted(u.full_name for u in users)[:5])
    more = f" and {len(users) - 5} more" if len(users) > 5 else ""
    return Done(f"Notified {names}{more}{note}", {"recipients": len(users)})


def _step_approval(db: Session, run: WorkflowRun, step: dict, values: dict,
                   index: int) -> Park:
    assignee = None
    routed = "HR"
    if step["approver"] == "manager":
        assignee = _user_for_employee(db, run.organisation_id,
                                      run.context.get("_manager_employee_id"))
        routed = assignee.full_name if assignee else "HR (no line manager account)"
    title = render(step["title"], values)[:240]
    approval = create_approval(
        db, workflow_actor(run), approval_type=WORKFLOW_APPROVAL, title=title,
        description=render(step.get("description"), values) or None, risk_level=RiskLevel.LOW,
        subject_type="workflow_run", subject_id=run.id,
        payload={"run_id": str(run.id), "step_index": index},
        # Without a named approver, people who manage employee records decide.
        required_permission="approvals.decide" if assignee else "employees.write",
        assignee_user_id=assignee.id if assignee else None,
    )
    return Park(f"Waiting for {routed} to decide “{title}”", approval_id=approval.id,
                output={"approval_id": str(approval.id)}, advance=False)


def _step_wait(step: dict, now: datetime, tz: ZoneInfo) -> Park:
    until = now + timedelta(days=step.get("days", 0), hours=step.get("hours", 0))
    return Park(f"Waiting until {until.astimezone(tz):%d %b %Y %H:%M}",
                until=until, output={"until": until.isoformat()})


def _step_condition(step: dict, values: dict) -> Done | Stop:
    conds = step["conditions"]
    if conditions_hold(conds, values, step.get("match", "all")):
        return Done("Conditions met; continuing")
    return Stop("Conditions not met; the run stopped here")


def _execute(db: Session, run: WorkflowRun, step: dict, index: int,
             now: datetime) -> Done | Park | Stop:
    values = _values(db, run, now)
    match step["type"]:
        case "notify":
            return _step_notify(db, run, step, values)
        case "request_approval":
            return _step_approval(db, run, step, values, index)
        case "wait":
            return _step_wait(step, now, org_tz(db, run.organisation_id))
        case "condition":
            return _step_condition(step, values)
    raise StepError(f"Unknown step type {step['type']!r}")


def _finish(db: Session, run: WorkflowRun, status: WorkflowRunStatus, outcome: str,
            now: datetime) -> None:
    run.status = status
    run.outcome = outcome[:300]
    run.finished_at = now
    run.next_attempt_at = None
    run.lease_until = None
    run.waiting_approval_id = None
    verb = {WorkflowRunStatus.COMPLETED: "completed", WorkflowRunStatus.STOPPED: "stopped",
            WorkflowRunStatus.FAILED: "failed", WorkflowRunStatus.CANCELLED: "cancelled"}[status]
    audit.record(db, workflow_actor(run), action=f"workflow.run_{verb}", category="automation",
                 entity_type="workflow_run", entity_id=run.id,
                 summary=f"{run.definition['name']}: run {verb}. {outcome}"[:1000])


def _alert_failure(db: Session, run: WorkflowRun) -> None:
    wf = run.workflow
    owner = db.get(User, wf.updated_by_user_id or wf.created_by_user_id) if (
        wf.updated_by_user_id or wf.created_by_user_id) else None
    people = [owner] if owner and owner.is_active else _users_with_role(
        db, run.organisation_id, "hr_manager")
    for u in people:
        notifications.notify(
            db, organisation_id=run.organisation_id, user_id=u.id, category="workflow",
            title=f"Workflow failed: {wf.name}", body=run.last_error,
            link=f"/automation?tab=runs&run={run.id}", severity=NotificationSeverity.WARNING,
            email=True)


def _record(db: Session, run: WorkflowRun, index: int, step: dict, status: WorkflowStepStatus,
            summary: str, started: datetime, now: datetime, *, output: dict | None = None,
            error: str | None = None, finished: bool = True) -> None:
    db.add(WorkflowStepRun(
        organisation_id=run.organisation_id, run_id=run.id, step_index=index,
        step_type=step["type"], attempt=run.attempts + 1, status=status, summary=summary[:500],
        output=output or {}, error=error, started_at=started,
        finished_at=now if finished else None))


def _close_parked_steps(db: Session, run: WorkflowRun, now: datetime) -> None:
    """A wait that has ended is marked done when the run resumes."""
    for s in db.scalars(select(WorkflowStepRun).where(
            WorkflowStepRun.run_id == run.id, WorkflowStepRun.step_type == "wait",
            WorkflowStepRun.status == WorkflowStepStatus.WAITING)):
        s.status = WorkflowStepStatus.SUCCEEDED
        s.summary = s.summary.replace("Waiting until", "Waited until")
        s.finished_at = now


def advance(db: Session, run_id: uuid.UUID, now: datetime) -> None:
    """Execute a claimed run until it parks, finishes or fails. Commits as it goes."""
    run = db.scalar(select(WorkflowRun).where(WorkflowRun.id == run_id)
                    .with_for_update(of=WorkflowRun))
    if not run or run.status != WorkflowRunStatus.RUNNING:
        db.rollback()
        return
    _close_parked_steps(db, run, now)
    steps = run.definition["steps"]
    while True:
        if run.current_step >= len(steps):
            _finish(db, run, WorkflowRunStatus.COMPLETED, f"All {len(steps)} steps done", now)
            db.commit()
            return
        index = run.current_step
        step = steps[index]
        started = now_utc()
        try:
            with db.begin_nested():
                result = _execute(db, run, step, index, now)
        except Exception as exc:  # noqa: BLE001 - every failure is recorded on the run
            permanent = isinstance(exc, StepError)
            message = str(exc) if permanent else f"{type(exc).__name__}: {exc}"
            log.warning("workflow step failed", extra={"run": str(run.id), "step": index})
            _record(db, run, index, step, WorkflowStepStatus.FAILED, "Step failed", started,
                    now_utc(), error=message[:2000])
            run.attempts += 1
            run.last_error = f"Step {index + 1}: {message}"[:2000]
            limit = run.definition.get("max_attempts", 3)
            if permanent or run.attempts >= limit:
                _finish(db, run, WorkflowRunStatus.FAILED,
                        f"Step {index + 1} failed after {run.attempts} attempt(s)", now)
                _alert_failure(db, run)
            else:
                run.status = WorkflowRunStatus.QUEUED
                run.next_attempt_at = now + BACKOFF[min(run.attempts - 1, len(BACKOFF) - 1)]
                run.lease_until = None
            db.commit()
            return
        if isinstance(result, Done):
            _record(db, run, index, step, WorkflowStepStatus.SUCCEEDED, result.summary,
                    started, now_utc(), output=result.output)
            run.current_step += 1
            run.attempts = 0
            run.last_error = None
            db.commit()
            continue
        if isinstance(result, Stop):
            _record(db, run, index, step, WorkflowStepStatus.STOPPED, result.summary, started,
                    now_utc(), output=result.output)
            _finish(db, run, WorkflowRunStatus.STOPPED, f"Step {index + 1}: {result.summary}",
                    now)
            db.commit()
            return
        # Park: a wait or an approval.
        _record(db, run, index, step, WorkflowStepStatus.WAITING, result.summary, started,
                now_utc(), output=result.output, finished=False)
        run.status = WorkflowRunStatus.WAITING
        run.attempts = 0
        run.last_error = None
        run.lease_until = None
        run.waiting_approval_id = result.approval_id
        run.next_attempt_at = result.until
        if result.advance:
            run.current_step += 1
        db.commit()
        return


def claim(now: datetime, limit: int = 20) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Lease due runs to this worker. Returns (run id, organisation id) pairs."""
    with system_session() as db:
        rows = db.execute(text("""
            UPDATE workflow_runs SET status = 'running', lease_until = :lease
            WHERE id IN (
                SELECT id FROM workflow_runs
                WHERE (status IN ('queued', 'waiting') AND waiting_approval_id IS NULL
                       AND next_attempt_at <= :now)
                   OR (status = 'running' AND lease_until < :now)
                ORDER BY next_attempt_at NULLS FIRST
                LIMIT :limit
                FOR UPDATE SKIP LOCKED)
            RETURNING id, organisation_id
        """), {"now": now, "lease": now + LEASE, "limit": limit}).all()
        db.commit()
    return [(r[0], r[1]) for r in rows]


def execute_due(now: datetime, limit: int = 20) -> int:
    claimed = claim(now, limit)
    for run_id, org_id in claimed:
        db = SessionLocal()
        db.info["org_id"] = org_id  # steps run under the tenant's RLS context
        try:
            advance(db, run_id, now)
        except Exception:  # noqa: BLE001 - the lease expires and the run is retried
            log.exception("workflow run crashed", extra={"run": str(run_id)})
            db.rollback()
        finally:
            db.close()
    return len(claimed)


def tick(now: datetime | None = None, *, read_documents: bool = True) -> dict[str, int]:
    """One pass of the worker: events → runs, schedules → runs, execute due runs, the
    scheduled HR jobs (checked once a minute), scheduled reports, send due emails, then read
    documents added to the policy library (unless the worker reads them on a thread of their
    own: see ``worker.DocumentReader``)."""
    now = now or now_utc()
    phases = [("events", lambda: dispatch_events(now)), ("scheduled", lambda: schedule_due(now)),
              ("executed", lambda: execute_due(now)), ("jobs", lambda: jobs.run_due(now)),
              ("reports", lambda: reports.run_due(now)),
              # A fresh clock, so emails queued by the runs and jobs above go out in this
              # same tick.
              ("emails", lambda: email_service.deliver_due(max(now, now_utc())))]
    if read_documents:
        phases.append(("knowledge", lambda: knowledge.index_due(max(now, now_utc()))))
    result = {}
    for name, phase in phases:
        with tracer.start_as_current_span(f"worker.{name}"):
            result[name] = phase()
    return result


# --- Approvals and cancellation ---------------------------------------------------------

@register_decision_handler(WORKFLOW_APPROVAL)
def _approval_decided(db: Session, approval: Approval, actor: Actor) -> None:
    run = db.scalar(select(WorkflowRun).where(WorkflowRun.id == approval.subject_id)
                    .with_for_update(of=WorkflowRun))
    if not run or run.status != WorkflowRunStatus.WAITING or \
            run.waiting_approval_id != approval.id:
        return  # the run was cancelled; the decision is still recorded
    index = int(approval.payload.get("step_index", run.current_step))
    step = run.definition["steps"][index]
    approved = approval.status == ApprovalStatus.APPROVED
    note = f": {approval.decision_note}" if approval.decision_note else ""
    for s in db.scalars(select(WorkflowStepRun).where(
            WorkflowStepRun.run_id == run.id, WorkflowStepRun.step_index == index,
            WorkflowStepRun.status == WorkflowStepStatus.WAITING)):
        s.status = WorkflowStepStatus.SUCCEEDED if approved or step.get(
            "on_reject") == "continue" else WorkflowStepStatus.STOPPED
        s.summary = f"{'Approved' if approved else 'Rejected'} by {actor.label}{note}"[:500]
        s.finished_at = now_utc()
    run.waiting_approval_id = None
    if approved or step.get("on_reject") == "continue":
        run.current_step = index + 1
        run.status = WorkflowRunStatus.QUEUED
        run.next_attempt_at = now_utc()
    else:
        _finish(db, run, WorkflowRunStatus.STOPPED,
                f"Step {index + 1}: rejected by {actor.label}{note}", now_utc())


def cancel_run(db: Session, actor: Actor, run: WorkflowRun, reason: str) -> None:
    """Caller holds the run lock and commits."""
    if run.waiting_approval_id:
        approval = db.get(Approval, run.waiting_approval_id)
        if approval:
            cancel_approval(db, actor, approval, f"Workflow run cancelled: {reason}")
    for s in db.scalars(select(WorkflowStepRun).where(
            WorkflowStepRun.run_id == run.id,
            WorkflowStepRun.status == WorkflowStepStatus.WAITING)):
        s.status = WorkflowStepStatus.STOPPED
        s.finished_at = now_utc()
    run.status = WorkflowRunStatus.CANCELLED
    run.outcome = f"Cancelled by {actor.label}: {reason}"[:300]
    run.finished_at = now_utc()
    run.next_attempt_at = None
    run.lease_until = None
    run.waiting_approval_id = None
