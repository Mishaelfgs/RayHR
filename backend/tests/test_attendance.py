from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.database.session import system_session
from app.models import (
    AttendanceRecord,
    AuditEvent,
    Employee,
    LeaveRequest,
    LeaveType,
    PublicHoliday,
    User,
)
from app.models.enums import ActorType, EmploymentStatus, LeaveRequestStatus
from app.schemas.attendance import ClockIn
from app.services import attendance as svc
from app.services.audit import Actor

# The ``login`` fixture re-authenticates one shared client: log in again before acting
# as a different user. Tenants use UTC, so local dates equal UTC dates.

API = "/api/v1/attendance"


def iso(d: date, hh: int, mm: int = 0) -> str:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=UTC).isoformat()


@pytest.fixture
def org(make_tenant):
    """employees[0] manages [1] and [2]; line_manager -> e0, employee -> e1."""
    t = make_tenant(n_employees=3)
    with system_session() as db:
        e = [db.get(Employee, x.id) for x in t.employees]
        e[1].manager_id = e[2].manager_id = e[0].id
        db.get(User, t.users["line_manager"].id).employee_id = e[0].id
        db.get(User, t.users["employee"].id).employee_id = e[1].id
        db.commit()
    return t


def test_clock_in_and_out(login, org):
    t = org
    emp = login(t.users["employee"])
    assert emp.get(f"{API}/me").json()["open_record"] is None
    r = emp.post(f"{API}/clock-in", json={"note": "Office"})
    assert r.status_code == 201 and r.json()["source"] == "clock"
    assert emp.post(f"{API}/clock-in", json={}).status_code == 409
    me = emp.get(f"{API}/me").json()
    assert me["linked"] and me["open_record"]["id"] == r.json()["id"]
    assert emp.post(f"{API}/clock-out", json={"break_minutes": 30}).status_code == 422  # > worked
    out = emp.post(f"{API}/clock-out", json={})
    assert out.status_code == 200 and out.json()["worked_minutes"] == 0
    assert emp.post(f"{API}/clock-out", json={}).status_code == 422
    # HR's account has no employee record, so there is nothing to clock.
    hr = login(t.users["hr_manager"])
    assert hr.get(f"{API}/me").json()["linked"] is False
    assert hr.post(f"{API}/clock-in", json={}).status_code == 422


def test_forgotten_clock_out_needs_a_correction(login, org):
    t = org
    with system_session() as db:
        start = datetime.now(UTC) - timedelta(hours=17)
        db.add(AttendanceRecord(organisation_id=t.org.id, employee_id=t.employees[1].id,
                                work_date=start.date(), clock_in=start))
        db.commit()
    emp = login(t.users["employee"])
    r = emp.post(f"{API}/clock-out", json={})
    assert r.status_code == 422 and "correction" in r.json()["detail"].lower()
    assert emp.post(f"{API}/clock-in", json={}).status_code == 409


def test_automated_actors_cannot_clock(org):
    with system_session() as db:
        db.info["org_id"] = org.org.id
        bot = Actor(ActorType.AGENT, None, "Bot", org.org.id)
        with pytest.raises(Exception, match="needs a person"):
            svc.clock_in(db, bot, ClockIn())


def test_corrections_go_through_the_line_manager(login, org):
    t = org
    day = date.today() - timedelta(days=3)
    emp = login(t.users["employee"])
    body = {"clock_in": iso(day, 9), "clock_out": iso(day, 17), "break_minutes": 30,
            "reason": "Forgot to clock in; was at the client site."}
    bad = {**body, "clock_out": iso(date.today() + timedelta(days=2), 9)}
    assert emp.post(f"{API}/corrections", json=bad).status_code == 422  # future / too long
    assert emp.post(f"{API}/corrections",
                    json={**body, "clock_out": iso(day, 8)}).status_code == 422
    c = emp.post(f"{API}/corrections", json=body)
    assert c.status_code == 201, c.text
    c = c.json()
    assert c["status"] == "pending" and c["can_cancel"]
    # The approval is the line manager's; the employee can't decide it.
    assert emp.post(f"/api/v1/approvals/{c['approval_id']}/decision",
                    json={"decision": "approve"}).status_code in (403, 404)
    lm = login(t.users["line_manager"])
    team = lm.get(f"{API}/corrections", params={"scope": "team"}).json()
    assert [x["id"] for x in team] == [c["id"]]
    assert lm.post(f"/api/v1/approvals/{c['approval_id']}/decision",
                   json={"decision": "approve", "note": "Confirmed"}).status_code == 200
    emp = login(t.users["employee"])
    recs = emp.get(f"{API}/records", params={"start": day.isoformat()}).json()
    assert len(recs) == 1 and recs[0]["source"] == "correction"
    assert recs[0]["worked_minutes"] == 450
    rec_id = recs[0]["id"]
    # Fixing that record: overlapping a new one is refused; a duplicate pending fix too.
    emp.post(f"{API}/corrections", json={**body, "clock_in": iso(day, 18),
                                         "clock_out": iso(day, 20), "break_minutes": 0})
    clash = {**body, "record_id": rec_id, "clock_out": iso(day, 19)}
    assert emp.post(f"{API}/corrections", json=clash).status_code == 201  # still pending: ok
    lm = login(t.users["line_manager"])
    pend = [x for x in lm.get(f"{API}/corrections", params={"scope": "team",
                                                            "status": "pending"}).json()]
    by_record = {x["record_id"]: x for x in pend}
    # Approve the new 18:00-20:00 record first, then the overlapping fix can't apply.
    assert lm.post(f"/api/v1/approvals/{by_record[None]['approval_id']}/decision",
                   json={"decision": "approve"}).status_code == 200
    assert lm.post(f"/api/v1/approvals/{by_record[rec_id]['approval_id']}/decision",
                   json={"decision": "approve"}).status_code == 409
    emp = login(t.users["employee"])
    again = emp.post(f"{API}/corrections", json={**body, "record_id": rec_id,
                                                 "break_minutes": 45})
    assert again.status_code == 409  # the earlier fix is still pending
    cancelled = emp.post(f"{API}/corrections/{by_record[rec_id]['id']}/cancel").json()
    assert cancelled["status"] == "cancelled"
    hr = login(t.users["hr_manager"])
    appr = hr.get("/api/v1/approvals", params={"status": "cancelled"}).json()["items"]
    assert by_record[rec_id]["approval_id"] in {a["id"] for a in appr}


def test_hr_manual_records_are_audited(login, org):
    t = org
    day = date.today() - timedelta(days=2)
    emp = login(t.users["employee"])
    body = {"employee_id": str(t.employees[2].id), "clock_in": iso(day, 8),
            "clock_out": iso(day, 12), "reason": "Paper timesheet"}
    assert emp.post(f"{API}/records", json=body).status_code == 403
    hr = login(t.users["hr_manager"])
    assert hr.post(f"{API}/records", json={**body, "reason": ""}).status_code == 422
    rec = hr.post(f"{API}/records", json=body)
    assert rec.status_code == 201 and rec.json()["source"] == "manual"
    rec = rec.json()
    assert hr.post(f"{API}/records", json={**body, "clock_in": iso(day, 11),
                                           "clock_out": iso(day, 13)}).status_code == 409
    upd = hr.put(f"{API}/records/{rec['id']}", json={
        "clock_in": iso(day, 8, 30), "clock_out": iso(day, 12), "reason": "Arrived late"})
    assert upd.status_code == 200 and upd.json()["worked_minutes"] == 210
    assert hr.post(f"{API}/records/{rec['id']}/delete",
                   json={"reason": "Duplicate entry"}).status_code == 204
    with system_session() as db:
        events = {e.action: e for e in db.scalars(select(AuditEvent).where(
            AuditEvent.organisation_id == t.org.id, AuditEvent.category == "attendance"))}
    edit = events["attendance.record_edited"].details
    assert edit["before"]["clock_in"].startswith(f"{day.isoformat()}T08:00")
    assert edit["reason"] == "Arrived late"
    assert "attendance.record_deleted" in events


def test_timesheet_and_absence_report(login, org):
    t = org
    mon = date(2026, 11, 2)
    days = [mon + timedelta(days=i) for i in range(7)]  # Mon 2 Nov .. Sun 8 Nov 2026
    with system_session() as db:
        lt = LeaveType(organisation_id=t.org.id, code="AL", name="Annual leave",
                       annual_entitlement_days=25)
        db.add(lt)
        db.flush()
        db.add(LeaveRequest(organisation_id=t.org.id, employee_id=t.employees[1].id,
                            leave_type_id=lt.id, start_date=days[1], end_date=days[1], days=1,
                            status=LeaveRequestStatus.APPROVED))
        db.add(PublicHoliday(organisation_id=t.org.id, holiday_date=days[2], name="Founders Day"))
        db.commit()
    hr = login(t.users["hr_manager"])
    for d in (days[0], days[4]):
        assert hr.post(f"{API}/records", json={
            "employee_id": str(t.employees[1].id), "clock_in": iso(d, 9), "clock_out": iso(d, 17),
            "break_minutes": 30, "reason": "Imported"}).status_code == 201
    rng = {"start": days[0].isoformat(), "end": days[6].isoformat()}
    # Before a tracking start date is set, nothing is called an absence.
    ts = hr.get(f"{API}/timesheet/{t.employees[1].id}", params=rng).json()
    assert ts["days_absent"] == 0
    assert hr.get(f"{API}/absences", params=rng).json()["rows"] == []
    assert hr.put(f"{API}/settings", json={"tracking_from": "2026-11-01"}).status_code == 200
    ts = hr.get(f"{API}/timesheet/{t.employees[1].id}", params=rng).json()
    kinds = {d["date"]: d["kind"] for d in ts["days"]}
    assert [kinds[d.isoformat()] for d in days] == [
        "worked", "leave", "holiday", "absent", "worked", "weekend", "weekend"]
    assert ts["total_minutes"] == 900 and ts["days_worked"] == 2 and ts["days_absent"] == 1
    report = hr.get(f"{API}/absences", params=rng).json()
    got = {(r["employee"]["id"], r["date"]) for r in report["rows"]}
    e = [str(x.id) for x in t.employees]
    workdays = [days[i].isoformat() for i in (0, 1, 3, 4)]
    assert got == ({(e[1], days[3].isoformat())} | {(e[0], d) for d in workdays}
                   | {(e[2], d) for d in workdays})
    # Line managers see their direct reports; employees see only their own timesheet.
    lm = login(t.users["line_manager"])
    assert {r["employee"]["id"] for r in lm.get(f"{API}/absences", params=rng).json()["rows"]} \
        == {e[1], e[2]}
    assert lm.get(f"{API}/timesheet/{e[1]}", params=rng).status_code == 200
    # People HR has marked as on leave or terminated aren't expected to clock in.
    with system_session() as db:
        db.get(Employee, t.employees[2].id).employment_status = EmploymentStatus.ON_LEAVE
        db.get(Employee, t.employees[0].id).employment_status = EmploymentStatus.TERMINATED
        db.commit()
    hr = login(t.users["hr_manager"])
    assert {r["employee"]["id"] for r in hr.get(f"{API}/absences", params=rng).json()["rows"]} \
        == {e[1]}
    emp = login(t.users["employee"])
    assert emp.get(f"{API}/timesheet/{e[2]}", params=rng).status_code == 404
    assert emp.get(f"{API}/absences", params=rng).json()["employees_checked"] == 0
    assert emp.get(f"{API}/records", params={**rng, "scope": "all"}).status_code == 403
    assert emp.put(f"{API}/settings", json={"tracking_from": None}).status_code == 403
    too_long = {"start": "2026-01-01", "end": "2026-12-01"}
    assert hr.get(f"{API}/timesheet/{e[1]}", params=too_long).status_code in (403, 422)


def test_tenant_isolation(make_tenant, login, org):
    hr = login(org.users["hr_manager"])
    d = date.today() - timedelta(days=1)
    hr.post(f"{API}/records", json={"employee_id": str(org.employees[1].id),
                                    "clock_in": iso(d, 9), "clock_out": iso(d, 10),
                                    "reason": "Test"})
    other = make_tenant()
    hr2 = login(other.users["hr_manager"])
    assert hr2.get(f"{API}/timesheet/{org.employees[1].id}").status_code == 404
    assert hr2.get(f"{API}/records", params={"scope": "all"}).json() == []
