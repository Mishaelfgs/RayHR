from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.automation import engine
from app.database.session import system_session
from app.models import (
    Approval,
    AuditEvent,
    Employee,
    Notification,
    User,
    WorkflowEvent,
    WorkflowRun,
    WorkflowStepRun,
)
from app.models.enums import ApprovalStatus

# The ``login`` fixture re-authenticates one shared client: log in again before acting
# as a different user.

API = "/api/v1/automation"


@pytest.fixture
def org(make_tenant):
    """employees[0] manages [1]; line_manager -> e0, employee -> e1."""
    t = make_tenant(n_employees=2)
    with system_session() as db:
        e = [db.get(Employee, x.id) for x in t.employees]
        e[1].manager_id = e[0].id
        db.get(User, t.users["line_manager"].id).employee_id = e[0].id
        db.get(User, t.users["employee"].id).employee_id = e[1].id
        db.commit()
    return t


def notify(recipients, title="Hello", body=None, link=None):
    return {"type": "notify", "recipients": recipients, "title": title, "body": body,
            "link": link}


def wf(name="Flow", trigger_type="manual", steps=None, **kw):
    return {"name": name, "trigger_type": trigger_type,
            "steps": steps or [notify([{"kind": "role", "role": "hr_manager"}])], **kw}


def create(client, body, activate=True):
    r = client.post(f"{API}/workflows", json=body)
    assert r.status_code == 201, r.text
    w = r.json()
    assert not w["is_active"]  # new workflows start switched off
    if activate:
        w = client.post(f"{API}/workflows/{w['id']}/activate").json()
        assert w["is_active"]
    return w


def runs_of(workflow_id):
    with system_session() as db:
        return list(db.scalars(select(WorkflowRun).where(WorkflowRun.workflow_id == workflow_id)
                               .order_by(WorkflowRun.created_at)))


def steps_of(run_id):
    with system_session() as db:
        return list(db.scalars(select(WorkflowStepRun).where(WorkflowStepRun.run_id == run_id)
                               .order_by(WorkflowStepRun.started_at)))


def inbox(user):
    with system_session() as db:
        return [n.title for n in db.scalars(select(Notification).where(
            Notification.user_id == user.id, Notification.category == "workflow"))]


def new_employee(client, org, number, manager=None):
    r = client.post("/api/v1/employees", json={
        "employee_number": number, "first_name": "Nia", "last_name": f"Starter{number}",
        "work_email": f"{number.lower()}-{org.org.id.hex[:6]}@example.com",
        "job_title": "Designer", "department_id": str(org.department.id),
        "manager_id": str(manager.id) if manager else None, "hire_date": "2026-12-01"})
    assert r.status_code == 201, r.text
    return r.json()


def test_validation(org, login):
    client = login(org.users["hr_manager"])
    bad = [
        wf(trigger_type="event", trigger_event="payroll.exploded"),
        wf(trigger_type="schedule"),  # no schedule
        wf(trigger_type="schedule", schedule={"frequency": "daily", "time": "09:00"},
           steps=[notify([{"kind": "employee"}])]),  # no employee on a schedule
        wf(steps=[notify([{"kind": "role", "role": "hr_manager"}],
                         title="{{employee.salary}}")]),
        wf(steps=[notify([{"kind": "role", "role": "hr_manager"}],
                         title="Hi {{employee.full_name")]),
        wf(steps=[notify([{"kind": "role", "role": "superuser"}])]),
        wf(trigger_type="event", trigger_event="document.published",
           steps=[{"type": "request_approval", "title": "OK?", "approver": "manager"}]),
        wf(steps=[notify([{"kind": "role", "role": "hr_manager"}]),
                  {"type": "wait", "days": 1}]),  # ends with a wait
        wf(conditions=[{"field": "employee.job_title", "op": "equals", "value": "x"}]),
    ]
    for body in bad:
        assert client.post(f"{API}/workflows", json=body).status_code == 422, body
    for step in [notify([{"kind": "role", "role": "hr_manager"}], link="https://evil.example"),
                 {"type": "wait", "days": 0, "hours": 0},
                 {"type": "condition", "conditions": [{"field": "today", "op": "equals"}]},
                 {"type": "shell", "command": "rm -rf /"}]:
        assert client.post(f"{API}/workflows", json=wf(steps=[step])).status_code == 422
    create(client, wf(name="Unique"), activate=False)
    assert client.post(f"{API}/workflows", json=wf(name="unique")).status_code == 409
    cat = client.get(f"{API}/catalogue").json()
    assert {e["key"] for e in cat["events"]} >= {"employee.created", "leave.approved"}


def test_event_workflow_with_approval(org, login):
    hr = login(org.users["hr_manager"])
    w = create(hr, wf(
        name="New starter", trigger_type="event", trigger_event="employee.created",
        conditions=[{"field": "employee.department", "op": "equals", "value": "engineering"}],
        steps=[
            notify([{"kind": "manager"}, {"kind": "role", "role": "hr_officer"}],
                   title="{{employee.first_name}} joins on {{employee.hire_date}}",
                   body="Manager: {{manager.full_name}}. {{organisation.name}}", link="/people"),
            {"type": "request_approval", "title": "Laptop for {{employee.full_name}}",
             "approver": "manager"},
            notify([{"kind": "role", "role": "hr_officer"}], title="Laptop approved"),
        ]))
    officer = login(org.users["hr_officer"])
    new_employee(officer, org, "N1", manager=org.employees[0])
    engine.tick()
    [run] = runs_of(w["id"])
    assert run.status.value == "waiting" and run.waiting_approval_id
    assert inbox(org.users["line_manager"]) == ["Nia joins on 1 December 2026"]
    assert "Nia joins on 1 December 2026" in inbox(org.users["hr_officer"])
    with system_session() as db:
        approval = db.get(Approval, run.waiting_approval_id)
        assert approval.assignee_user_id == org.users["line_manager"].id
        assert approval.requested_by_type.value == "workflow"
        assert approval.title == "Laptop for Nia StarterN1"
        # Events and runs are idempotent: re-dispatching starts nothing new.
        ev = db.get(WorkflowEvent, run.event_id)
        assert ev.processed_at and ev.runs_started == 1
        wf_obj = run.workflow
        assert engine.new_run(db, db.merge(wf_obj), trigger=run.trigger,
                              key=run.idempotency_key, context={},
                              now=engine.now_utc()) is None
    engine.tick()
    assert runs_of(w["id"])[0].status.value == "waiting"  # nothing moves without a person

    mgr = login(org.users["line_manager"])
    r = mgr.post(f"/api/v1/approvals/{run.waiting_approval_id}/decision",
                 json={"decision": "approve"})
    assert r.status_code == 200, r.text
    engine.tick()
    run = runs_of(w["id"])[0]
    assert run.status.value == "completed" and run.outcome == "All 3 steps done"
    steps = steps_of(run.id)
    assert [s.status.value for s in steps] == ["succeeded"] * 3
    assert steps[1].summary.startswith("Approved by")
    assert "Laptop approved" in inbox(org.users["hr_officer"])

    # The start condition filters: someone outside Engineering starts nothing.
    with system_session() as db:
        db.get(Employee, org.employees[1].id).department_id = None
        db.commit()
    hr = login(org.users["hr_manager"])
    hr.put(f"{API}/workflows/{w['id']}", json=wf(
        name="New starter", trigger_type="event", trigger_event="employee.created",
        conditions=[{"field": "employee.job_title", "op": "contains", "value": "engineer"}],
        steps=[notify([{"kind": "role", "role": "hr_officer"}])]))
    login(org.users["hr_officer"])
    new_employee(officer, org, "N2")  # a Designer
    engine.tick()
    assert len(runs_of(w["id"])) == 1
    with system_session() as db:
        actions = set(db.scalars(select(AuditEvent.action).where(
            AuditEvent.organisation_id == org.org.id, AuditEvent.category == "automation")))
    assert {"workflow.created", "workflow.activated", "workflow.updated",
            "workflow.run_completed"} <= actions


def test_schedule_and_wait(org, login):
    hr = login(org.users["hr_manager"])
    w = create(hr, wf(name="Morning", trigger_type="schedule",
                      schedule={"frequency": "daily", "time": "09:00"},
                      steps=[notify([{"kind": "role", "role": "hr_manager"}], title="Day one"),
                             {"type": "wait", "days": 1},
                             notify([{"kind": "role", "role": "hr_manager"}], title="Day two")]))
    slot = datetime.fromisoformat(w["next_run_at"])
    assert slot.astimezone(UTC).hour == 9 and slot > datetime.now(UTC)
    engine.tick(slot - timedelta(seconds=1))
    assert runs_of(w["id"]) == []
    engine.tick(slot + timedelta(seconds=1))
    engine.tick(slot + timedelta(seconds=2))  # the same slot never starts twice
    [run] = runs_of(w["id"])
    assert run.status.value == "waiting" and run.trigger.value == "schedule"
    assert inbox(org.users["hr_manager"]) == ["Day one"]
    engine.tick(slot + timedelta(hours=23))
    assert runs_of(w["id"])[0].status.value == "waiting"
    engine.tick(slot + timedelta(days=1, seconds=5))  # also tomorrow's scheduled slot
    runs = runs_of(w["id"])
    assert runs[0].status.value == "completed"
    assert [s.summary.split(" ")[0] for s in steps_of(runs[0].id)] == ["Notified", "Waited",
                                                                       "Notified"]
    assert len(runs) == 2


def test_next_occurrence():
    tz = ZoneInfo("Europe/London")
    after = datetime(2026, 3, 28, 12, 0, tzinfo=UTC)  # Saturday, the day before BST
    daily = engine.next_occurrence({"frequency": "daily", "time": "09:00"}, tz, after)
    assert daily == datetime(2026, 3, 29, 8, 0, tzinfo=UTC)  # 09:00 BST
    weekly = engine.next_occurrence({"frequency": "weekly", "time": "07:30", "weekday": 0},
                                    tz, after)
    assert weekly == datetime(2026, 3, 30, 6, 30, tzinfo=UTC)
    monthly = engine.next_occurrence({"frequency": "monthly", "time": "10:00", "day": 28},
                                     tz, after)
    assert monthly == datetime(2026, 4, 28, 9, 0, tzinfo=UTC)


def test_retries_failure_and_manual_retry(org, login, monkeypatch):
    hr = login(org.users["hr_manager"])
    w = create(hr, wf(name="Flaky", max_attempts=2))
    calls = []

    def boom(db, run, step, values):
        calls.append(1)
        raise RuntimeError("mail server down")

    monkeypatch.setattr(engine, "_step_notify", boom)
    r = hr.post(f"{API}/workflows/{w['id']}/run", json={})
    assert r.status_code == 201 and r.json()["status"] == "queued"
    now = engine.now_utc()
    engine.tick(now)
    [run] = runs_of(w["id"])
    assert run.status.value == "queued" and run.attempts == 1
    assert run.next_attempt_at > now + timedelta(seconds=50)  # backing off
    engine.tick(now + timedelta(seconds=30))
    assert len(calls) == 1
    engine.tick(now + timedelta(minutes=2))
    run = runs_of(w["id"])[0]
    assert run.status.value == "failed" and "mail server down" in run.last_error
    assert [s.attempt for s in steps_of(run.id)] == [1, 2]
    assert inbox(org.users["hr_manager"]) == ["Workflow failed: Flaky"]

    monkeypatch.undo()
    assert hr.post(f"{API}/runs/{run.id}/retry").json()["status"] == "queued"
    engine.tick()
    detail = hr.get(f"{API}/runs/{run.id}").json()
    assert detail["status"] == "completed"
    assert [s["status"] for s in detail["steps"]] == ["failed", "failed", "succeeded"]
    assert hr.post(f"{API}/runs/{run.id}/retry").status_code == 422


def test_crashed_worker_lease_expires(org, login):
    hr = login(org.users["hr_manager"])
    w = create(hr, wf(name="Durable"))
    hr.post(f"{API}/workflows/{w['id']}/run", json={})
    now = engine.now_utc()
    engine.claim(now)  # a worker leases the run, then dies before running it
    assert runs_of(w["id"])[0].status.value == "running"
    engine.tick(now + timedelta(minutes=1))
    assert runs_of(w["id"])[0].status.value == "running"  # lease still held
    engine.tick(now + timedelta(minutes=6))
    assert runs_of(w["id"])[0].status.value == "completed"


def test_manual_runs_cancel_and_rejection(org, login):
    hr = login(org.users["hr_manager"])
    w = create(hr, wf(name="Check", steps=[
        {"type": "request_approval", "title": "Go ahead for {{employee.full_name}}?",
         "approver": "hr"},
        notify([{"kind": "employee"}], title="Approved"),
    ]), activate=False)
    assert w["needs_employee"]
    assert hr.post(f"{API}/workflows/{w['id']}/run", json={}).status_code == 422  # off
    hr.post(f"{API}/workflows/{w['id']}/activate")
    assert hr.post(f"{API}/workflows/{w['id']}/run", json={}).status_code == 422  # no one
    e1 = str(org.employees[1].id)
    first = hr.post(f"{API}/workflows/{w['id']}/run", json={"employee_id": e1}).json()
    assert first["subject"] == "First1 Last1" and first["started_by_name"]
    engine.tick()
    run = hr.get(f"{API}/runs/{first['id']}").json()
    assert run["status"] == "waiting" and "_employee_id" not in run["context"]
    approval_id = run["waiting_approval_id"]

    mgr = login(org.users["line_manager"])  # HR approvals need employees.write
    assert mgr.post(f"/api/v1/approvals/{approval_id}/decision",
                    json={"decision": "approve"}).status_code == 403
    hr = login(org.users["hr_manager"])
    assert hr.post(f"{API}/runs/{first['id']}/cancel", json={"reason": "x"}).status_code == 422
    r = hr.post(f"{API}/runs/{first['id']}/cancel", json={"reason": "Started by mistake"})
    assert r.json()["status"] == "cancelled"
    with system_session() as db:
        assert db.get(Approval, approval_id).status == ApprovalStatus.CANCELLED
    assert hr.post(f"{API}/runs/{first['id']}/cancel",
                   json={"reason": "again"}).status_code == 422

    second = hr.post(f"{API}/workflows/{w['id']}/run", json={"employee_id": e1}).json()
    engine.tick()
    approval_id = hr.get(f"{API}/runs/{second['id']}").json()["waiting_approval_id"]
    officer = login(org.users["hr_officer"])
    assert officer.post(f"/api/v1/approvals/{approval_id}/decision",
                        json={"decision": "reject"}).status_code == 422  # needs a reason
    officer.post(f"/api/v1/approvals/{approval_id}/decision",
                 json={"decision": "reject", "note": "Not needed"})
    engine.tick()
    run = officer.get(f"{API}/runs/{second['id']}").json()
    assert run["status"] == "stopped" and "Not needed" in run["outcome"]
    assert inbox(org.users["employee"]) == []

    # Editing a workflow never changes a run that already started.
    hr = login(org.users["hr_manager"])
    third = hr.post(f"{API}/workflows/{w['id']}/run", json={"employee_id": e1}).json()
    hr.put(f"{API}/workflows/{w['id']}", json=wf(name="Check", steps=[
        notify([{"kind": "role", "role": "hr_manager"}], title="Version two")]))
    engine.tick()
    run = hr.get(f"{API}/runs/{third['id']}").json()
    assert run["workflow_version"] == 1 and run["status"] == "waiting"
    assert hr.delete(f"{API}/workflows/{w['id']}").status_code == 422  # has runs


def test_permissions_and_isolation(org, make_tenant, login):
    hr = login(org.users["hr_manager"])
    w = create(hr, wf(name="Mine"))
    run = hr.post(f"{API}/workflows/{w['id']}/run", json={}).json()
    draft = create(hr, wf(name="Draft"), activate=False)
    assert draft["can_delete"]
    assert hr.delete(f"{API}/workflows/{draft['id']}").status_code == 204

    officer = login(org.users["hr_officer"])
    assert officer.get(f"{API}/workflows").status_code == 200
    assert officer.get(f"{API}/runs/{run['id']}").status_code == 200
    assert officer.post(f"{API}/workflows", json=wf(name="Nope")).status_code == 403
    assert officer.post(f"{API}/workflows/{w['id']}/run", json={}).status_code == 403
    assert officer.post(f"{API}/workflows/{w['id']}/deactivate").status_code == 403
    for role in ("line_manager", "employee"):
        c = login(org.users[role])
        assert c.get(f"{API}/workflows").status_code == 403
        assert c.get(f"{API}/summary").status_code == 403

    other = make_tenant(n_employees=1)
    c = login(other.users["hr_manager"])
    assert c.get(f"{API}/workflows/{w['id']}").status_code == 404
    assert c.get(f"{API}/runs/{run['id']}").status_code == 404
    assert c.post(f"{API}/workflows/{w['id']}/run", json={}).status_code == 404
    assert c.get(f"{API}/workflows").json() == []
    assert c.get(f"{API}/runs").json()["total"] == 0
    # A workflow can't notify someone in another organisation.
    body = wf(name="Cross", steps=[notify([{"kind": "user",
                                            "user_id": str(org.users["employee"].id)}])])
    assert c.post(f"{API}/workflows", json=body).status_code == 422

    s = login(org.users["hr_manager"]).get(f"{API}/summary").json()
    assert s["active_workflows"] == 1 and s["queued"] == 1


def test_leave_and_document_events(org, login):
    hr = login(org.users["hr_manager"])
    lt = hr.post("/api/v1/leave/types", json={
        "code": "AL", "name": "Annual leave", "annual_entitlement_days": 20}).json()
    title = "{{leave.type}}: {{leave.start_date}}, {{leave.days}} days"
    approved = create(hr, wf(name="Leave approved", trigger_type="event",
                             trigger_event="leave.approved",
                             steps=[notify([{"kind": "employee"}, {"kind": "manager"}],
                                           title=title)]))
    published = create(hr, wf(name="Published", trigger_type="event",
                              trigger_event="document.published",
                              conditions=[{"field": "document.requires_acknowledgement",
                                           "op": "equals", "value": "yes"}],
                              steps=[notify([{"kind": "role", "role": "line_manager"}],
                                            title="Remind your team: {{document.title}}")]))
    start = datetime(2027, 3, 1).date()  # a Monday
    emp = login(org.users["employee"])
    req = emp.post("/api/v1/leave/requests", json={
        "leave_type_id": lt["id"], "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=1)).isoformat()}).json()
    engine.tick()
    assert runs_of(approved["id"]) == []  # requested, not approved yet
    login(org.users["line_manager"]).post(f"/api/v1/approvals/{req['approval_id']}/decision",
                                          json={"decision": "approve"})
    engine.tick()
    [run] = runs_of(approved["id"])
    assert run.status.value == "completed"
    expected = "Annual leave: 1 March 2027, 2 days"
    assert inbox(org.users["employee"]) == inbox(org.users["line_manager"]) == [expected]

    hr = login(org.users["hr_manager"])
    for title, ack in [("Handbook", "true"), ("Menu", "false")]:
        r = hr.post("/api/v1/documents", data={"title": title, "category": "policy",
                                               "visibility": "company",
                                               "requires_acknowledgement": ack},
                    files={"file": ("a.txt", b"Read me", "text/plain")})
        assert r.status_code == 201, r.text
    engine.tick()
    assert [r.context["document.title"] for r in runs_of(published["id"])] == ["Handbook"]
    assert "Remind your team: Handbook" in inbox(org.users["line_manager"])


def test_templates_are_valid(org, login):
    from app.automation.catalogue import TEMPLATES
    hr = login(org.users["hr_manager"])
    assert hr.get(f"{API}/catalogue").json()["templates"] == TEMPLATES
    for t in TEMPLATES:
        assert hr.post(f"{API}/workflows", json=t).status_code == 201, t["name"]
