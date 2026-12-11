from datetime import UTC, date, datetime, timedelta

import pytest

from app.database.session import system_session
from app.models import Employee, User
from app.models.enums import ActorType
from app.schemas.learning import RecordCompletionInput
from app.services import learning as svc
from app.services.audit import Actor

# The ``login`` fixture re-authenticates one shared client: log in again before acting
# as a different user. Tenants use UTC.

API = "/api/v1/learning"
TODAY = datetime.now(UTC).date()


def course(code: str, **kw) -> dict:
    return {"code": code, "title": f"Course {code}", "delivery": "online", **kw}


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


def test_add_months_is_calendar_arithmetic():
    assert svc.add_months(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert svc.add_months(date(2028, 2, 29), 12) == date(2029, 2, 28)
    assert svc.add_months(date(2026, 11, 15), 14) == date(2028, 1, 15)


def test_catalogue_and_self_enrolment(login, org):
    t = org
    hr = login(t.users["hr_manager"])
    r = hr.post(f"{API}/courses", json=course("sec-101", url="https://learn.example.com/sec"))
    assert r.status_code == 201 and r.json()["code"] == "SEC-101"
    open_id = r.json()["id"]
    assert hr.post(f"{API}/courses", json=course("SEC-101")).status_code == 409
    bad = course("X-1", url="javascript:alert(1)")
    assert hr.post(f"{API}/courses", json=bad).status_code == 422
    closed = hr.post(f"{API}/courses", json=course("LEAD-1", self_enrol=False)).json()
    gone = hr.post(f"{API}/courses", json=course("OLD-1")).json()
    assert hr.post(f"{API}/courses/{gone['id']}/archive").json()["is_active"] is False

    emp = login(t.users["employee"])
    assert emp.post(f"{API}/courses", json=course("NOPE")).status_code == 403
    listed = {c["code"]: c for c in emp.get(f"{API}/courses").json()}
    assert set(listed) == {"SEC-101", "LEAD-1"}  # archived courses are hidden
    assert listed["SEC-101"]["can_enrol"] and not listed["LEAD-1"]["can_enrol"]
    # include_archived is for HR only; for others it is ignored.
    assert len(emp.get(f"{API}/courses", params={"include_archived": True}).json()) == 2
    a = emp.post(f"{API}/courses/{open_id}/enrol", json={})
    assert a.status_code == 201
    assert a.json()["source"] == "self" and a.json()["status"] == "assigned"
    assert emp.post(f"{API}/courses/{open_id}/enrol", json={}).status_code == 409
    assert emp.post(f"{API}/courses/{closed['id']}/enrol", json={}).status_code == 422
    assert emp.post(f"{API}/courses/{gone['id']}/enrol", json={}).status_code == 422
    assert emp.get(f"{API}/courses/{open_id}").json()["my_status"] == "assigned"
    # People withdraw their own enrolments.
    r = emp.post(f"{API}/assignments/{a.json()['id']}/cancel", json={"reason": "Not now"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert emp.get(f"{API}/courses/{open_id}").json()["can_enrol"] is True


def test_assign_complete_and_verify(login, org):
    t = org
    e = [str(x.id) for x in t.employees]
    hr = login(t.users["hr_manager"])
    c = hr.post(f"{API}/courses", json=course("FIRE-1", verification_required=True,
                                               validity_months=12, due_days=14)).json()
    lm = login(t.users["line_manager"])
    # Managers assign only to their direct reports.
    assert lm.post(f"{API}/assignments", json={"course_id": c["id"],
                                               "employee_ids": [e[0]]}).status_code == 403
    assert lm.post(f"{API}/assignments", json={"course_id": c["id"], "employee_ids": [e[1]],
                                               "due_date": (TODAY - timedelta(days=1)).isoformat()
                                               }).status_code == 422
    out = lm.post(f"{API}/assignments", json={"course_id": c["id"], "employee_ids": [e[1], e[2]]})
    assert out.status_code == 201
    created = out.json()["created"]
    assert len(created) == 2 and all(x["source"] == "manager" for x in created)
    assert created[0]["due_date"] == (TODAY + timedelta(days=14)).isoformat()
    again = lm.post(f"{API}/assignments", json={"course_id": c["id"], "employee_ids": [e[1]]})
    assert again.json()["created"] == []
    assert again.json()["skipped"][0]["reason"].startswith("Already")
    aid = next(x["id"] for x in created if x["employee"]["id"] == e[1])
    # Only the person taking the course reports progress.
    assert lm.post(f"{API}/assignments/{aid}/start").status_code == 403

    emp = login(t.users["employee"])
    assert emp.get(f"{API}/assignments/{aid}").json()["can_progress"] is True
    assert emp.post(f"{API}/assignments/{aid}/start").json()["status"] == "in_progress"
    future = (TODAY + timedelta(days=1)).isoformat()
    assert emp.post(f"{API}/assignments/{aid}/complete",
                    json={"completed_on": future}).status_code == 422
    assert emp.post(f"{API}/assignments/{aid}/complete",
                    json={"completed_on": "2023-01-01"}).status_code == 422  # before hire
    r = emp.post(f"{API}/assignments/{aid}/complete", json={"completed_on": TODAY.isoformat()})
    assert r.json()["status"] == "awaiting_verification" and r.json()["expires_on"] is None
    assert emp.post(f"{API}/assignments/{aid}/verify",
                    json={"decision": "approve"}).status_code == 403
    assert emp.post(f"{API}/assignments/{aid}/cancel", json={"reason": "x" * 5}).status_code == 403

    lm = login(t.users["line_manager"])
    assert lm.get(f"{API}/summary").json()["team_to_verify"] == 1
    todo = lm.get(f"{API}/assignments", params={"scope": "team", "state": "to_verify"}).json()
    assert [x["id"] for x in todo["items"]] == [aid] and todo["items"][0]["can_verify"]
    assert lm.post(f"{API}/assignments/{aid}/verify",
                   json={"decision": "reject"}).status_code == 422  # needs a reason
    r = lm.post(f"{API}/assignments/{aid}/verify",
                json={"decision": "reject", "note": "Certificate missing"})
    assert r.json()["status"] == "in_progress" and r.json()["completed_on"] is None

    emp = login(t.users["employee"])
    done = (TODAY - timedelta(days=2)).isoformat()
    emp.post(f"{API}/assignments/{aid}/complete", json={"completed_on": done, "note": "Attached"})
    lm = login(t.users["line_manager"])
    r = lm.post(f"{API}/assignments/{aid}/verify", json={"decision": "approve"}).json()
    assert r["status"] == "completed" and r["verified_by"] == t.users["line_manager"].full_name
    assert r["expires_on"] == svc.add_months(TODAY - timedelta(days=2), 12).isoformat()
    # A manager can withdraw what they assigned; employees can't see colleagues' records.
    other = next(x["id"] for x in created if x["employee"]["id"] == e[2])
    assert lm.post(f"{API}/assignments/{other}/cancel",
                   json={"reason": "Role change"}).json()["status"] == "cancelled"
    emp = login(t.users["employee"])
    assert emp.get(f"{API}/assignments/{other}").status_code == 404
    assert emp.get(f"{API}/assignments", params={"scope": "all"}).status_code == 403
    assert emp.get(f"{API}/summary").json()["completed"] == 1


def test_recorded_completions_and_compliance(login, org):
    t = org
    e = [str(x.id) for x in t.employees]
    hr = login(t.users["hr_manager"])
    c = hr.post(f"{API}/courses", json=course("GDPR-1", mandatory=True, validity_months=12,
                                               due_days=21)).json()
    nearly = TODAY - timedelta(days=350)  # expires in about two weeks
    long_ago = date(2024, 6, 1)
    for emp_id, d in ((e[1], nearly), (e[2], long_ago)):
        r = hr.post(f"{API}/assignments/record", json={"course_id": c["id"], "employee_id": emp_id,
                                                      "completed_on": d.isoformat(),
                                                      "note": "Imported certificate"})
        assert r.status_code == 201 and r.json()["status"] == "completed"
    assert hr.post(f"{API}/assignments/record", json={
        "course_id": c["id"], "employee_id": e[0], "completed_on": TODAY.isoformat(),
        "note": ""}).status_code == 422  # a note is required
    rep = hr.get(f"{API}/compliance").json()
    cc = next(x for x in rep["courses"] if x["course"]["code"] == "GDPR-1")
    assert cc["audience"] == 3
    states = {i["employee"]["id"]: i["state"] for i in cc["items"]}
    assert states == {e[0]: "missing", e[1]: "expiring", e[2]: "expired"}

    out = hr.post(f"{API}/courses/{c['id']}/assign-mandatory").json()
    due = {x["employee"]["id"]: x["due_date"] for x in out["created"]}
    assert due[e[1]] == svc.add_months(nearly, 12).isoformat()
    assert due[e[0]] == due[e[2]] == (TODAY + timedelta(days=21)).isoformat()
    cc = next(x for x in hr.get(f"{API}/compliance").json()["courses"]
              if x["course"]["code"] == "GDPR-1")
    assert {i["state"] for i in cc["items"]} == {"assigned"}
    assert hr.post(f"{API}/courses/{c['id']}/assign-mandatory").json()["created"] == []

    # Line managers see their direct reports only.
    lm = login(t.users["line_manager"])
    cc = lm.get(f"{API}/compliance").json()["courses"][0]
    assert cc["audience"] == 2
    assert lm.post(f"{API}/courses/{c['id']}/assign-mandatory").status_code == 403
    assert lm.post(f"{API}/assignments/record", json={
        "course_id": c["id"], "employee_id": e[1], "completed_on": TODAY.isoformat(),
        "note": "Saw it"}).status_code == 403
    # Automated actors never record or verify completions.
    with system_session() as db:
        bot = Actor(ActorType.AGENT, None, "agent", t.org.id)
        with pytest.raises(Exception, match="automated"):
            svc.record_completion(db, bot, RecordCompletionInput(
                course_id=c["id"], employee_id=e[0], completed_on=TODAY, note="Agent says so"))


def test_tenant_isolation(login, org, make_tenant):
    t = org
    hr = login(t.users["hr_manager"])
    c = hr.post(f"{API}/courses", json=course("ISO-1")).json()
    a = hr.post(f"{API}/assignments", json={"course_id": c["id"],
                                            "employee_ids": [str(t.employees[1].id)]})
    aid = a.json()["created"][0]["id"]
    other = make_tenant(n_employees=1)
    hr2 = login(other.users["hr_manager"])
    assert hr2.get(f"{API}/courses/{c['id']}").status_code == 404
    assert hr2.get(f"{API}/assignments/{aid}").status_code == 404
    assert hr2.get(f"{API}/courses").json() == []
    assert hr2.post(f"{API}/assignments", json={"course_id": c["id"], "employee_ids": [
        str(other.employees[0].id)]}).status_code == 404
