from datetime import date

import pytest
from sqlalchemy import select

from app.database.session import system_session
from app.models import AuditEvent, Employee, User
from app.models.enums import ActorType, EmploymentStatus
from app.schemas.performance import ManagerAssessmentInput
from app.services import performance as svc
from app.services.audit import Actor

# The ``login`` fixture re-authenticates one shared client: log in again before acting
# as a different user.

API = "/api/v1/performance"
CYCLE = {"name": "2026 year-end", "starts_on": "2026-01-01", "ends_on": "2026-12-31",
         "self_review_due": "2026-12-19", "manager_review_due": "2027-01-16"}


@pytest.fixture
def org(make_tenant, login):
    """employees[0] manages employees[1] and [2]. line_manager -> e0, employee -> e1.
    e3 has left; e4 joins after the cycle ends. One active cycle."""
    t = make_tenant(n_employees=5)
    with system_session() as db:
        e = [db.get(Employee, x.id) for x in t.employees]
        e[1].manager_id = e[2].manager_id = e[0].id
        e[3].employment_status = EmploymentStatus.TERMINATED
        e[4].hire_date = date(2027, 2, 1)
        db.get(User, t.users["line_manager"].id).employee_id = e[0].id
        db.get(User, t.users["employee"].id).employee_id = e[1].id
        db.commit()
    hr = login(t.users["hr_manager"])
    c = hr.post(f"{API}/cycles", json=CYCLE)
    assert c.status_code == 201, c.text
    act = hr.post(f"{API}/cycles/{c.json()['id']}/activate")
    assert act.status_code == 200, act.text
    t.cycle, t.created = act.json()["cycle"], act.json()["created"]
    t.reviews = {r["employee"]["id"]: r for r in
                 hr.get(f"{API}/reviews", params={"scope": "all"}).json()["items"]}
    return t


def _rid(t, i):
    return t.reviews[str(t.employees[i].id)]["id"]


def test_cycle_setup_and_activation(make_tenant, login, org):
    t = org
    # Active and on-leave staff hired by the end of the period; leavers and later joiners not.
    assert t.created == 3 and t.cycle["reviews_total"] == 3
    assert set(t.reviews) == {str(e.id) for e in t.employees[:3]}
    assert t.reviews[str(t.employees[1].id)]["reviewer"]["id"] == str(t.employees[0].id)
    assert t.reviews[str(t.employees[0].id)]["reviewer"] is None
    hr = login(t.users["hr_manager"])
    assert hr.post(f"{API}/cycles/{t.cycle['id']}/activate").status_code == 422
    assert hr.patch(f"{API}/cycles/{t.cycle['id']}",
                    json={"ends_on": "2027-01-31"}).status_code == 422
    assert hr.patch(f"{API}/cycles/{t.cycle['id']}",
                    json={"manager_review_due": "2027-01-20"}).status_code == 200
    assert hr.post(f"{API}/cycles", json=CYCLE).status_code == 409
    bad = {**CYCLE, "name": "Backwards", "ends_on": "2025-12-31"}
    assert hr.post(f"{API}/cycles", json=bad).status_code == 422
    # Drafts are invisible to employees, and only HR can create cycles.
    draft = hr.post(f"{API}/cycles", json={**CYCLE, "name": "Next year"}).json()
    emp = login(t.users["employee"])
    assert emp.get(f"{API}/cycles/{draft['id']}").status_code == 404
    assert [c["name"] for c in emp.get(f"{API}/cycles").json()] == ["2026 year-end"]
    assert emp.post(f"{API}/cycles", json={**CYCLE, "name": "Mine"}).status_code == 403
    assert emp.get(f"{API}/reviews", params={"scope": "all"}).status_code == 403
    # Sync picks up someone who becomes eligible later.
    with system_session() as db:
        db.get(Employee, t.employees[4].id).hire_date = date(2026, 6, 1)
        db.commit()
    hr = login(t.users["hr_manager"])
    assert hr.post(f"{API}/cycles/{t.cycle['id']}/sync").json()["created"] == 1
    assert hr.post(f"{API}/cycles/{t.cycle['id']}/sync").json()["created"] == 0


def test_review_flow_and_visibility(login, org):
    t = org
    rid = _rid(t, 1)
    emp = login(t.users["employee"])
    r = emp.put(f"{API}/reviews/{rid}/self", json={"text": "Draft thoughts", "self_rating": 4})
    assert r.status_code == 200 and r.json()["status"] == "self_assessment"
    assert emp.put(f"{API}/reviews/{rid}/manager",
                   json={"text": "x", "rating": 5}).status_code == 403
    # The manager can't see the draft or write yet.
    lm = login(t.users["line_manager"])
    seen = lm.get(f"{API}/reviews/{rid}").json()
    assert seen["viewer"] == "reviewer" and seen["self_assessment"] is None
    assert lm.put(f"{API}/reviews/{rid}/manager", json={"text": "x"}).status_code == 403
    emp = login(t.users["employee"])
    assert emp.put(f"{API}/reviews/{rid}/self", json={"submit": True}).status_code == 422
    r = emp.put(f"{API}/reviews/{rid}/self",
                json={"text": "Shipped the API.", "self_rating": 4, "submit": True}).json()
    assert r["status"] == "manager_assessment" and not r["can_edit_self"]
    lm = login(t.users["line_manager"])
    seen = lm.get(f"{API}/reviews/{rid}").json()
    assert seen["self_assessment"] == "Shipped the API." and seen["can_edit_manager"]
    assert lm.put(f"{API}/reviews/{rid}/manager",
                  json={"text": "Solid year", "submit": True}).status_code == 422
    assert lm.put(f"{API}/reviews/{rid}/manager",
                  json={"text": "Solid year", "rating": 6}).status_code == 422
    assert lm.put(f"{API}/reviews/{rid}/manager",
                  json={"text": "Draft view", "rating": 3}).status_code == 200
    # Draft rating stays private to the reviewer (HR can't see it either).
    emp = login(t.users["employee"])
    mine = emp.get(f"{API}/reviews/{rid}").json()
    assert mine["rating"] is None and mine["manager_assessment"] is None
    hr = login(t.users["hr_manager"])
    assert hr.get(f"{API}/reviews/{rid}").json()["rating"] is None
    lm = login(t.users["line_manager"])
    r = lm.put(f"{API}/reviews/{rid}/manager",
               json={"text": "Solid year", "rating": 4, "submit": True}).json()
    assert r["status"] == "awaiting_acknowledgement"
    emp = login(t.users["employee"])
    mine = emp.get(f"{API}/reviews/{rid}").json()
    assert mine["rating"] == 4 and mine["can_acknowledge"]
    assert emp.get(f"{API}/summary").json()["reviews_to_acknowledge"] == 1
    r = emp.post(f"{API}/reviews/{rid}/acknowledge", json={"comment": "Thanks"}).json()
    assert r["status"] == "completed" and r["employee_comment"] == "Thanks"
    kinds = [e["kind"] for e in emp.get(f"{API}/reviews/{rid}/events").json()]
    assert kinds == ["acknowledged", "manager_submitted", "self_submitted", "created"]
    # HR reopens with a reason; the reviewer can amend.
    hr = login(t.users["hr_manager"])
    assert hr.post(f"{API}/reviews/{rid}/reopen", json={"note": ""}).status_code == 422
    r = hr.post(f"{API}/reviews/{rid}/reopen", json={"note": "Rating typo"}).json()
    assert r["status"] == "manager_assessment" and r["rating"] is None  # draft again
    lm = login(t.users["line_manager"])
    assert lm.get(f"{API}/reviews/{rid}").json()["rating"] == 4
    with system_session() as db:
        actions = set(db.scalars(select(AuditEvent.action).where(
            AuditEvent.organisation_id == t.org.id, AuditEvent.category == "performance")))
    assert {"performance.review_submitted", "performance.review_reopened"} <= actions
    # A closed cycle is read-only.
    hr = login(t.users["hr_manager"])
    assert hr.post(f"{API}/cycles/{t.cycle['id']}/close").status_code == 200
    lm = login(t.users["line_manager"])
    assert lm.put(f"{API}/reviews/{rid}/manager", json={"text": "x"}).status_code == 422


def test_review_access_and_hr_fallback(login, org):
    t = org
    emp = login(t.users["employee"])
    assert emp.get(f"{API}/reviews/{_rid(t, 2)}").status_code == 404  # a colleague's
    assert [r["employee"]["id"] for r in
            emp.get(f"{API}/reviews").json()["items"]] == [str(t.employees[1].id)]
    lm = login(t.users["line_manager"])
    team = lm.get(f"{API}/reviews", params={"scope": "team"}).json()["items"]
    assert {r["employee"]["id"] for r in team} == {str(t.employees[1].id),
                                                  str(t.employees[2].id)}
    # HR can't write a review whose reviewer has an account...
    hr = login(t.users["hr_manager"])
    hr.post(f"{API}/reviews/{_rid(t, 1)}/skip-self", json={"note": "Long-term absence"})
    assert hr.put(f"{API}/reviews/{_rid(t, 1)}/manager", json={"text": "x"}).status_code == 403
    # ...but can when there is no reviewer account (e0 has no manager).
    r = hr.post(f"{API}/reviews/{_rid(t, 0)}/skip-self", json={"note": "Exec review"}).json()
    assert r["status"] == "manager_assessment" and r["can_edit_manager"]
    assert hr.put(f"{API}/reviews/{_rid(t, 0)}/manager",
                  json={"text": "Board view", "rating": 5, "submit": True}).status_code == 200
    # Reassigning: not to the employee themself; drafts aren't handed over.
    rid = _rid(t, 2)
    assert hr.post(f"{API}/reviews/{rid}/reviewer",
                   json={"reviewer_id": str(t.employees[2].id)}).status_code == 422
    r = hr.post(f"{API}/reviews/{rid}/reviewer", json={"reviewer_id": str(t.employees[1].id),
                                                      "note": "Interim lead"}).json()
    assert r["reviewer"]["id"] == str(t.employees[1].id)
    emp = login(t.users["employee"])
    assert emp.get(f"{API}/reviews", params={"scope": "team"}).json()["total"] == 1


def test_automated_actors_cannot_rate(org):
    t = org
    with system_session() as db:
        db.info["org_id"] = t.org.id
        bot = Actor(ActorType.AGENT, None, "Review agent", t.org.id)
        with pytest.raises(Exception, match="human decision"):
            svc.save_manager(db, bot, frozenset({"performance.manage"}),
                             _rid(t, 1), ManagerAssessmentInput(text="x", rating=5, submit=True))


def test_goals_and_check_ins(login, org):
    t = org
    emp = login(t.users["employee"])
    g = emp.post(f"{API}/goals", json={"title": "Ship payslips", "cycle_id": t.cycle["id"]})
    assert g.status_code == 201, g.text
    g = g.json()
    assert g["employee"]["id"] == str(t.employees[1].id) and g["status"] == "not_started"
    assert emp.post(f"{API}/goals", json={"title": "Not mine",
                                          "employee_id": str(t.employees[2].id)}).status_code == 404
    lm = login(t.users["line_manager"])
    assert lm.post(f"{API}/goals", json={"title": "Mentor a joiner",
                                         "employee_id": str(t.employees[2].id)}).status_code == 201
    url = f"{API}/goals/{g['id']}/check-ins"
    assert lm.post(url, json={"progress": 80, "status": "completed"}).status_code == 422
    assert lm.post(url, json={"progress": 10, "status": "cancelled"}).status_code == 422
    r = lm.post(url, json={"progress": 40, "status": "at_risk", "note": "Blocked"})
    assert r.status_code == 201 and r.json()["progress"] == 40
    emp = login(t.users["employee"])
    assert emp.get(f"{API}/summary").json()["goals_at_risk"] == 1
    done = emp.post(url, json={"progress": 100, "status": "completed"}).json()
    assert done["status"] == "completed" and not done["can_edit"]
    assert emp.patch(f"{API}/goals/{g['id']}", json={"title": "Renamed"}).status_code == 422
    assert emp.post(url, json={"progress": 90, "status": "on_track"}).status_code == 422
    assert emp.post(url, json={"progress": 90, "status": "on_track",
                               "note": "Found a bug"}).status_code == 201
    assert [c["progress"] for c in emp.get(url).json()] == [90, 100, 40]
    assert len(emp.get(f"{API}/goals", params={"mine": True}).json()) == 1
    # Line manager sees the whole team; a colleague's goal is not visible to the employee.
    lm = login(t.users["line_manager"])
    assert len(lm.get(f"{API}/goals").json()) == 2
    other = [x for x in lm.get(f"{API}/goals").json() if x["id"] != g["id"]][0]
    emp = login(t.users["employee"])
    assert emp.get(f"{API}/goals/{other['id']}").status_code == 404
    # Goals can only be linked to an active cycle.
    hr = login(t.users["hr_manager"])
    hr.post(f"{API}/cycles/{t.cycle['id']}/close")
    emp = login(t.users["employee"])
    assert emp.post(f"{API}/goals", json={"title": "Late goal",
                                          "cycle_id": t.cycle["id"]}).status_code == 422


def test_tenant_isolation(make_tenant, login, org):
    other = make_tenant()
    hr = login(other.users["hr_manager"])
    assert hr.get(f"{API}/cycles/{org.cycle['id']}").status_code == 404
    assert hr.get(f"{API}/reviews/{_rid(org, 1)}").status_code == 404
    assert hr.get(f"{API}/cycles").json() == []
    assert hr.get(f"{API}/reviews", params={"scope": "all"}).json()["total"] == 0
