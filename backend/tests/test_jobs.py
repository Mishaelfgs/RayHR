"""Scheduled HR jobs: future-dated terminations, leave accrual and carry-over."""

import dataclasses
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.automation import jobs
from app.database.session import system_session
from app.models import (
    AuditEvent,
    Employee,
    LeaveAdjustment,
    LeaveRequest,
    LeaveType,
    Notification,
    ScheduledJobRun,
    User,
)
from app.models.enums import (
    EmploymentStatus,
    LeaveAccrual,
    LeaveRequestStatus,
)
from app.services.leave import accrued_entitlement, carry_over, expire_carry_over
from tests.conftest import PASSWORD

TODAY = date.today()
NOW = datetime.now(UTC)


@pytest.fixture
def org(make_tenant):
    """employee user -> employees[1] (reports to employees[0], the line manager)."""
    t = make_tenant(n_employees=3)
    with system_session() as db:
        db.get(Employee, t.employees[1].id).manager_id = t.employees[0].id
        db.get(User, t.users["line_manager"].id).employee_id = t.employees[0].id
        db.get(User, t.users["employee"].id).employee_id = t.employees[1].id
        db.commit()
    return t


def run(org, key, today):
    job = jobs.JOBS[key]
    return jobs.run_job(org.org.id, job, job.period(today), today, datetime.now(UTC))


def job_run(org, key):
    with system_session() as db:
        return db.scalar(select(ScheduledJobRun).where(
            ScheduledJobRun.organisation_id == org.org.id, ScheduledJobRun.job_key == key))


def schedule_termination(login, org, emp, last_day):
    officer = login(org.users["hr_officer"])
    r = officer.post(f"/api/v1/employees/{emp.id}/termination",
                     json={"termination_date": last_day.isoformat(), "reason": "Resigned"})
    assert r.status_code == 202, r.text
    hr = login(org.users["hr_manager"])
    assert hr.post(f"/api/v1/approvals/{r.json()['id']}/decision",
                   json={"decision": "approve"}).status_code == 200
    return hr


# --- Future-dated terminations ------------------------------------------------------------

def test_future_termination_is_scheduled_then_ended_by_the_job(org, login):
    emp = org.employees[1]
    last_day = TODAY + timedelta(days=21)
    # Leave after the last day is withdrawn when the end is approved; leave before it stays.
    early = TODAY + timedelta(days=7)
    early += timedelta(days=(7 - early.weekday()) % 7)
    with system_session() as db:
        lt = LeaveType(organisation_id=org.org.id, code="UNP", name="Unpaid",
                       annual_entitlement_days=0, tracks_balance=False)
        db.add(lt)
        db.flush()
        before = LeaveRequest(organisation_id=org.org.id, employee_id=emp.id,
                              leave_type_id=lt.id, start_date=early, end_date=early, days=1,
                              status=LeaveRequestStatus.APPROVED)
        after = LeaveRequest(organisation_id=org.org.id, employee_id=emp.id, leave_type_id=lt.id,
                             start_date=last_day + timedelta(days=3),
                             end_date=last_day + timedelta(days=3), days=1,
                             status=LeaveRequestStatus.APPROVED)
        db.add_all([before, after])
        db.commit()
        before_id, after_id = before.id, after.id

    hr = schedule_termination(login, org, emp, last_day)
    body = hr.get(f"/api/v1/employees/{emp.id}").json()
    assert body["employment_status"] == "active"
    assert body["termination_date"] == last_day.isoformat()
    history = hr.get(f"/api/v1/employees/{emp.id}/history").json()
    assert "termination_scheduled" in {h["event_type"] for h in history}
    assert "terminated" not in {h["event_type"] for h in history}
    with system_session() as db:
        assert db.get(LeaveRequest, before_id).status == LeaveRequestStatus.APPROVED
        assert db.get(LeaveRequest, after_id).status == LeaveRequestStatus.CANCELLED
    login(org.users["employee"])  # still employed: can sign in

    # On the last day nothing happens; the night after, employment ends.
    assert run(org, "terminations", last_day) is True
    assert job_run(org, "terminations").summary == "No employment ended today"
    assert hr.get(f"/api/v1/employees/{emp.id}").json()["employment_status"] == "active"
    assert run(org, "terminations", last_day) is False  # this period already ran
    assert run(org, "terminations", last_day + timedelta(days=1)) is True
    hr = login(org.users["hr_manager"])
    body = hr.get(f"/api/v1/employees/{emp.id}").json()
    assert body["employment_status"] == "terminated"
    assert body["termination_date"] == last_day.isoformat()
    hr.cookies.clear()
    assert hr.post("/api/v1/auth/login", json={"email": org.users["employee"].email,
                                               "password": PASSWORD}).status_code == 401
    with system_session() as db:
        ended = db.scalar(select(AuditEvent).where(
            AuditEvent.organisation_id == org.org.id, AuditEvent.action == "employee.terminated"))
        assert ended.actor_type.value == "system"
        assert ended.actor_label == "Scheduled job: End employment after the last day"
        runs = list(db.scalars(select(ScheduledJobRun).where(
            ScheduledJobRun.organisation_id == org.org.id,
            ScheduledJobRun.job_key == "terminations").order_by(ScheduledJobRun.period)))
        assert [r.details["ended"] for r in runs] == [0, 1]


def test_scheduled_termination_can_be_withdrawn(org, login):
    emp = org.employees[2]
    last_day = TODAY + timedelta(days=30)
    hr = schedule_termination(login, org, emp, last_day)
    officer = login(org.users["hr_officer"])
    r = officer.post(f"/api/v1/employees/{emp.id}/termination/cancel",
                     json={"reason": "Withdrew resignation"})
    assert r.status_code == 200 and r.json()["termination_date"] is None
    assert officer.post(f"/api/v1/employees/{emp.id}/termination/cancel",
                        json={"reason": "Again"}).status_code == 422
    assert login(org.users["employee"]).post(
        f"/api/v1/employees/{emp.id}/termination/cancel",
        json={"reason": "Me"}).status_code == 403
    run(org, "terminations", last_day + timedelta(days=5))
    hr = login(org.users["hr_manager"])
    assert hr.get(f"/api/v1/employees/{emp.id}").json()["employment_status"] == "active"
    events = {h["event_type"] for h in hr.get(f"/api/v1/employees/{emp.id}/history").json()}
    assert {"termination_scheduled", "termination_cancelled"} <= events


def test_termination_limits(org, login):
    officer = login(org.users["hr_officer"])
    r = officer.post(f"/api/v1/employees/{org.employees[2].id}/termination",
                     json={"termination_date": (TODAY + timedelta(days=400)).isoformat(),
                           "reason": "Too far"})
    assert r.status_code == 422
    # A termination approved on or after the last day still ends employment at once.
    hr = schedule_termination(login, org, org.employees[2], TODAY)
    assert hr.get(f"/api/v1/employees/{org.employees[2].id}").json()[
        "employment_status"] == "terminated"


# --- Accrual ------------------------------------------------------------------------------

def test_monthly_accrual_is_calculated_not_stored():
    hire = date(2024, 1, 15)
    a = Decimal(12)
    up = accrued_entitlement(a, 2026, hire, None, LeaveAccrual.UPFRONT, date(2026, 2, 3))
    assert up == 12
    # Through 28 February: 59 of 365 days -> 1.94 -> 2.0
    assert accrued_entitlement(a, 2026, hire, None, LeaveAccrual.MONTHLY,
                               date(2026, 2, 3)) == Decimal(2)
    assert accrued_entitlement(a, 2026, hire, None, LeaveAccrual.MONTHLY,
                               date(2026, 12, 1)) == 12
    assert accrued_entitlement(a, 2026, hire, None, LeaveAccrual.MONTHLY,
                               date(2025, 12, 31)) == 0
    # Joined 1 July 2026: through September, 92 days -> 3.02 -> 3.0
    assert accrued_entitlement(a, 2026, date(2026, 7, 1), None, LeaveAccrual.MONTHLY,
                               date(2026, 9, 10)) == Decimal(3)
    # Leaver: nothing accrues after the last day
    assert accrued_entitlement(a, 2026, hire, date(2026, 3, 31), LeaveAccrual.MONTHLY,
                               date(2026, 12, 1)) == accrued_entitlement(
        a, 2026, hire, date(2026, 3, 31), LeaveAccrual.MONTHLY, date(2026, 3, 1))


def test_monthly_type_balance_and_booking(org, login):
    hr = login(org.users["hr_manager"])
    lt = hr.post("/api/v1/leave/types", json={
        "code": "ML", "name": "Monthly leave", "annual_entitlement_days": 24,
        "accrual": "monthly"}).json()
    assert lt["accrual"] == "monthly"
    emp = login(org.users["employee"])
    [bal] = [b for b in emp.get("/api/v1/leave/balances",
                                params={"year": TODAY.year}).json()
             if b["leave_type"]["code"] == "ML"]
    expected = accrued_entitlement(Decimal(24), TODAY.year, date(2024, 1, 15), None,
                                   LeaveAccrual.MONTHLY, TODAY)
    assert bal["entitlement"] == 24 and bal["accrued"] == float(expected)
    assert bal["available"] == float(expected) and bal["accrual"] == "monthly"
    # Booking is checked against what will have accrued by the month the leave starts.
    nxt = date(TODAY.year + 1, 1, 5)
    nxt += timedelta(days=(7 - nxt.weekday()) % 7)
    p = emp.post("/api/v1/leave/requests/preview", json={
        "leave_type_id": lt["id"], "start_date": nxt.isoformat(),
        "end_date": (nxt + timedelta(days=4)).isoformat()}).json()
    assert p["balance_before"] == 2 and any("Insufficient" in x for x in p["problems"])


def test_leave_type_rules(org, login):
    hr = login(org.users["hr_manager"])
    assert hr.post("/api/v1/leave/types", json={
        "code": "X1", "name": "X", "annual_entitlement_days": 0, "tracks_balance": False,
        "carry_over_max_days": 5}).status_code == 422
    assert hr.post("/api/v1/leave/types", json={
        "code": "X2", "name": "X", "annual_entitlement_days": 10,
        "carry_over_expiry_month": 3}).status_code == 422
    assert hr.post("/api/v1/leave/types", json={
        "code": "X3", "name": "X", "annual_entitlement_days": 10, "carry_over_max_days": 5,
        "carry_over_expiry_month": 13}).status_code == 422


# --- Carry-over ---------------------------------------------------------------------------

def test_carry_over_and_expiry(org, login):
    hr = login(org.users["hr_manager"])
    lt = hr.post("/api/v1/leave/types", json={
        "code": "AL", "name": "Annual leave", "annual_entitlement_days": 20,
        "carry_over_max_days": 5, "carry_over_expiry_month": 3}).json()
    hr.post("/api/v1/leave/types", json={"code": "NC", "name": "No carry",
                                         "annual_entitlement_days": 10})
    last, this = TODAY.year - 1, TODAY.year
    e0, e1 = org.employees[0], org.employees[1]
    with system_session() as db:
        def leave(emp, start, days, status=LeaveRequestStatus.APPROVED):
            db.add(LeaveRequest(organisation_id=org.org.id, employee_id=emp.id,
                                leave_type_id=lt["id"], start_date=start,
                                end_date=start + timedelta(days=days), days=days,
                                status=status))
        leave(e0, date(last, 6, 1), 18)  # 2 unused: carries 2
        leave(e1, date(this, 2, 2), 2)  # e1 carries 5, uses 2 by the deadline
        db.commit()

    assert run(org, "leave_carry_over", date(this, 1, 1)) is True
    r = job_run(org, "leave_carry_over")
    assert r.status.value == "succeeded" and "Annual leave 12 days for 3 balance(s)" in r.summary
    assert run(org, "leave_carry_over", date(this, 1, 2)) is False  # once a year

    def bal(emp, year):
        c = login(org.users["hr_manager"])
        return next(b for b in c.get("/api/v1/leave/balances",
                                     params={"year": year, "employee_id": str(emp.id)}).json()
                    if b["leave_type"]["code"] == "AL")

    assert bal(e0, last)["adjustments"] == -2 and bal(e0, last)["available"] == 0
    assert bal(e0, this)["adjustments"] == 2
    assert bal(e1, last)["adjustments"] == -5 and bal(e1, last)["available"] == 15
    assert bal(e1, this)["adjustments"] == 5
    # Idempotent even if called again directly
    with system_session() as db:
        db.info["rls_bypass"] = False
        db.info["org_id"] = org.org.id
        actor = jobs.job_actor(org.org.id, jobs.JOBS["leave_carry_over"])
        assert carry_over(db, actor, last)["adjustments"] == 0

    # Expiry at the end of March: e1 used 2 of 5 carried days, so 3 expire; e0 used none of
    # 2 and employees[2] none of 5.
    assert run(org, "leave_carry_over_expiry", date(this, 4, 1)) is True
    assert "Annual leave 10 days" in job_run(org, "leave_carry_over_expiry").summary
    assert bal(e1, this)["adjustments"] == 2  # +5 carried, -3 expired
    assert bal(e0, this)["adjustments"] == 0
    with system_session() as db:
        kinds = sorted((a.kind.value, float(a.days)) for a in db.scalars(
            select(LeaveAdjustment).where(LeaveAdjustment.employee_id == e1.id)))
        assert kinds == [("carry_over_expired", -3.0), ("carry_over_in", 5.0),
                         ("carry_over_out", -5.0)]
        db.info["rls_bypass"] = False
        db.info["org_id"] = org.org.id
        actor = jobs.job_actor(org.org.id, jobs.JOBS["leave_carry_over_expiry"])
        assert expire_carry_over(db, actor, this, 3)["expired_days"] == {}
    adjustments = login(org.users["hr_manager"]).get(
        "/api/v1/leave/adjustments", params={"year": this, "employee_id": str(e1.id)}).json()
    assert {a["kind"] for a in adjustments} == {"carry_over_in", "carry_over_expired"}


# --- Runner -------------------------------------------------------------------------------

def test_failed_job_is_retried_then_alerts(org, login, monkeypatch):
    def boom(db, actor, today):
        raise RuntimeError("database on fire")

    monkeypatch.setitem(jobs.JOBS, "terminations",
                        dataclasses.replace(jobs.JOBS["terminations"], run=boom))
    assert run(org, "terminations", TODAY) is True
    r = job_run(org, "terminations")
    assert r.status.value == "failed" and r.attempts == 1 and "database on fire" in r.error
    assert r.next_attempt_at > NOW
    assert run(org, "terminations", TODAY) is False  # waiting for its retry time

    hr = login(org.users["hr_manager"])
    assert hr.get("/api/v1/automation/summary").json()["jobs_failed"] == 1
    listed = {j["key"]: j for j in hr.get("/api/v1/automation/jobs").json()}
    assert set(listed) == set(jobs.JOBS)
    assert listed["terminations"]["last_run"]["status"] == "failed"
    page = hr.get("/api/v1/automation/jobs/runs", params={"status": "failed"}).json()
    assert [x["id"] for x in page["items"]] == [str(r.id)]
    officer = login(org.users["hr_officer"])
    assert officer.get("/api/v1/automation/jobs").status_code == 200
    assert officer.post(f"/api/v1/automation/jobs/runs/{r.id}/retry").status_code == 403
    assert login(org.users["employee"]).get("/api/v1/automation/jobs").status_code == 403

    # Retried until the last attempt, then HR managers are alerted.
    for _ in range(jobs.MAX_ATTEMPTS - 1):
        with system_session() as db:
            db.get(ScheduledJobRun, r.id).next_attempt_at = datetime.now(UTC) - timedelta(
                seconds=1)
            db.commit()
        assert run(org, "terminations", TODAY) is True
    r = job_run(org, "terminations")
    assert r.attempts == jobs.MAX_ATTEMPTS and r.next_attempt_at is None
    with system_session() as db:
        assert db.scalar(select(Notification).where(
            Notification.user_id == org.users["hr_manager"].id,
            Notification.title == "Scheduled job failed: End employment after the last day"))

    hr = login(org.users["hr_manager"])
    again = hr.post(f"/api/v1/automation/jobs/runs/{r.id}/retry")
    assert again.status_code == 200 and again.json()["attempts"] == 0
    monkeypatch.undo()
    assert run(org, "terminations", TODAY) is True
    assert job_run(org, "terminations").status.value == "succeeded"
    assert hr.post(f"/api/v1/automation/jobs/runs/{r.id}/retry").status_code == 422


def test_run_due_covers_every_job_and_is_tenant_scoped(org, make_tenant, login):
    other = make_tenant(n_employees=1)
    jobs.run_due(datetime.now(UTC), force=True)
    with system_session() as db:
        mine = {r.job_key for r in db.scalars(select(ScheduledJobRun).where(
            ScheduledJobRun.organisation_id == org.org.id))}
        assert mine == set(jobs.JOBS)
    assert jobs.run_due(datetime.now(UTC)) == 0  # checked at most once a minute
    hr = login(other.users["hr_manager"])
    runs = hr.get("/api/v1/automation/jobs/runs").json()["items"]
    with system_session() as db:
        ids = {str(r.id) for r in db.scalars(select(ScheduledJobRun).where(
            ScheduledJobRun.organisation_id == other.org.id))}
    assert {r["id"] for r in runs} == ids
    with system_session() as db:
        assert db.get(Employee, org.employees[0].id).employment_status == \
            EmploymentStatus.ACTIVE
