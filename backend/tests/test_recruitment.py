from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.database.session import system_session
from app.models import AuditEvent, Employee, User
from app.models.enums import ActorType
from app.schemas.recruitment import StageMove
from app.services import recruitment as svc
from app.services.audit import Actor

# Note: the ``login`` fixture re-authenticates one shared client, so always log in again
# before acting as a different user.


def _req_body(**kw):
    return {"title": "Software Engineer", "headcount": 1, "employment_type": "full_time",
            "justification": "Backfill for a leaver in the platform team.",
            "salary_min": 50000, "salary_max": 65000, **kw}


@pytest.fixture
def org(make_tenant, login):
    """Line manager linked to employees[0]. One approved requisition with an open vacancy."""
    t = make_tenant(n_employees=3)
    with system_session() as db:
        db.get(User, t.users["line_manager"].id).employee_id = t.employees[0].id
        db.commit()
    lm = login(t.users["line_manager"])
    r = lm.post("/api/v1/recruitment/requisitions",
                json=_req_body(department_id=str(t.department.id), headcount=2))
    assert r.status_code == 201, r.text
    t.req = r.json()
    hr = login(t.users["hr_manager"])
    assert hr.post(f"/api/v1/approvals/{t.req['approval_id']}/decision",
                   json={"decision": "approve"}).status_code == 200
    v = hr.post("/api/v1/recruitment/vacancies", json={
        "requisition_id": t.req["id"],
        "description": "Build and run the services behind RayHR's platform."})
    assert v.status_code == 201, v.text
    t.vac = hr.post(f"/api/v1/recruitment/vacancies/{v.json()['id']}/status",
                    json={"action": "open"}).json()
    return t


def _apply(client, vac_id, email="ada@example.com", first="Ada", last="Lovelace"):
    r = client.post(f"/api/v1/recruitment/vacancies/{vac_id}/applications", json={
        "candidate": {"first_name": first, "last_name": last, "email": email,
                      "source": "referral"}})
    assert r.status_code == 201, r.text
    return r.json()


def test_requisition_needs_approval_before_a_vacancy(make_tenant, login):
    t = make_tenant()
    lm = login(t.users["line_manager"])
    req = lm.post("/api/v1/recruitment/requisitions", json=_req_body()).json()
    assert req["status"] == "pending_approval" and req["reference"] == "REQ-0001"
    assert req["requested_by"]["id"] == str(t.users["line_manager"].id)
    # The requester cannot approve their own requisition
    assert lm.post(f"/api/v1/approvals/{req['approval_id']}/decision",
                   json={"decision": "approve"}).status_code == 403
    hr = login(t.users["hr_officer"])
    r = hr.post("/api/v1/recruitment/vacancies", json={
        "requisition_id": req["id"], "description": "A description long enough to pass."})
    assert r.status_code == 422 and "approved requisition" in r.json()["detail"]
    assert hr.post(f"/api/v1/approvals/{req['approval_id']}/decision",
                   json={"decision": "reject", "note": "No budget this quarter"}).status_code == 200
    got = hr.get(f"/api/v1/recruitment/requisitions/{req['id']}").json()
    assert got["status"] == "rejected" and got["decision_note"] == "No budget this quarter"
    lm = login(t.users["line_manager"])
    second = lm.post("/api/v1/recruitment/requisitions", json=_req_body(title="QA")).json()
    assert second["reference"] == "REQ-0002"


def test_validation_and_permissions(make_tenant, login):
    t = make_tenant()
    emp = login(t.users["employee"])
    assert emp.get("/api/v1/recruitment/requisitions").status_code == 403
    assert emp.post("/api/v1/recruitment/requisitions", json=_req_body()).status_code == 403
    lm = login(t.users["line_manager"])
    assert lm.post("/api/v1/recruitment/requisitions",
                   json=_req_body(salary_min=80000, salary_max=60000)).status_code == 422
    assert lm.post("/api/v1/recruitment/requisitions",
                   json=_req_body(justification="short")).status_code == 422
    # Line managers do not see the talent pool
    assert lm.get("/api/v1/recruitment/candidates").status_code == 403


def test_pipeline_state_machine_and_history(org, login):
    hr = login(org.users["hr_officer"])
    a = _apply(hr, org.vac["id"])
    assert a["stage"] == "applied" and set(a["allowed_moves"]) == {
        "screening", "rejected", "withdrawn"}
    base = f"/api/v1/recruitment/applications/{a['id']}"
    # Cannot skip stages or hire by moving
    assert hr.post(f"{base}/move", json={"to_stage": "offer"}).status_code == 422
    assert hr.post(f"{base}/move", json={"to_stage": "hired"}).status_code == 422
    # Rejection needs a reason
    assert hr.post(f"{base}/move", json={"to_stage": "rejected"}).status_code == 422
    for stage in ("screening", "interview"):
        assert hr.post(f"{base}/move", json={"to_stage": stage}).json()["stage"] == stage
    r = hr.post(f"{base}/move", json={"to_stage": "rejected",
                                      "note": "Role needs deeper Postgres experience"})
    assert r.json()["stage"] == "rejected"
    assert r.json()["rejection_reason"] == "Role needs deeper Postgres experience"
    # Reopening needs an explanation
    assert hr.post(f"{base}/move", json={"to_stage": "screening"}).status_code == 422
    r = hr.post(f"{base}/move", json={"to_stage": "screening", "note": "Rejected in error"})
    assert r.json()["stage"] == "screening" and r.json()["rejection_reason"] is None
    events = hr.get(f"{base}/events").json()
    assert [e["to_stage"] for e in events] == [
        "screening", "rejected", "interview", "screening", "applied"]
    vac = hr.get(f"/api/v1/recruitment/vacancies/{org.vac['id']}").json()
    assert vac["stage_counts"] == {"screening": 1}
    # Same candidate cannot apply twice
    r = hr.post(f"/api/v1/recruitment/vacancies/{org.vac['id']}/applications",
                json={"candidate_id": a["candidate"]["id"]})
    assert r.status_code == 409


def test_hiring_manager_sees_their_pipeline_and_adds_feedback(org, login, make_tenant):
    hr = login(org.users["hr_officer"])
    a = _apply(hr, org.vac["id"])
    lm = login(org.users["line_manager"])
    apps = lm.get(f"/api/v1/recruitment/vacancies/{org.vac['id']}/applications").json()
    assert [x["id"] for x in apps] == [a["id"]] and apps[0]["allowed_moves"] == []
    base = f"/api/v1/recruitment/applications/{a['id']}"
    feedback = {"note": "Strong system design answers"}
    assert lm.post(f"{base}/notes", json=feedback).status_code == 204
    assert lm.post(f"{base}/move", json={"to_stage": "screening"}).status_code == 403
    assert lm.get(f"{base}/events").json()[0]["note"] == "Strong system design answers"
    # A requisition someone else raised is invisible to this line manager
    hr = login(org.users["hr_officer"])
    other_req = hr.post("/api/v1/recruitment/requisitions", json=_req_body(title="Analyst")).json()
    lm = login(org.users["line_manager"])
    assert lm.get(f"/api/v1/recruitment/requisitions/{other_req['id']}").status_code == 404
    assert {r["id"] for r in lm.get("/api/v1/recruitment/requisitions").json()["items"]} == {
        org.req["id"]}


def test_hire_creates_employee_and_fills_requisition(org, login):
    hr = login(org.users["hr_officer"])
    first = _apply(hr, org.vac["id"])
    second = _apply(hr, org.vac["id"], email="grace@example.com", first="Grace", last="Hopper")
    third = _apply(hr, org.vac["id"], email="alan@example.com", first="Alan", last="Turing")
    for app in (first, second, third):
        for stage in ("screening", "interview", "offer"):
            hr.post(f"/api/v1/recruitment/applications/{app['id']}/move",
                    json={"to_stage": stage})
    start = (date.today() + timedelta(days=30)).isoformat()
    body = {"employee_number": "NEW-001", "work_email": "ada.lovelace@corp.example",
            "hire_date": start}
    # HR officer can run the pipeline but not make the final hiring decision
    assert hr.post(f"/api/v1/recruitment/applications/{first['id']}/hire",
                   json=body).status_code == 403
    m = login(org.users["hr_manager"])
    assert m.get(f"/api/v1/recruitment/applications/{first['id']}").json()["can_hire"] is True
    r = m.post(f"/api/v1/recruitment/applications/{first['id']}/hire", json=body)
    assert r.status_code == 200, r.text
    hired = r.json()
    assert hired["stage"] == "hired" and hired["employee_id"]
    emp = m.get(f"/api/v1/employees/{hired['employee_id']}").json()
    assert emp["full_name"] == "Ada Lovelace" and emp["employment_status"] == "onboarding"
    assert emp["department"]["id"] == str(org.department.id)
    assert emp["manager"]["id"] == str(org.employees[0].id)
    assert emp["hire_date"] == start
    # Duplicate employee number rolls everything back
    r = m.post(f"/api/v1/recruitment/applications/{second['id']}/hire",
               json={**body, "work_email": "grace@corp.example"})
    assert r.status_code == 409
    assert m.get(f"/api/v1/recruitment/applications/{second['id']}").json()["stage"] == "offer"
    r = m.post(f"/api/v1/recruitment/applications/{second['id']}/hire",
               json={**body, "employee_number": "NEW-002", "work_email": "grace@corp.example"})
    assert r.status_code == 200
    # Headcount reached: requisition filled, vacancy closed, nobody auto-rejected
    req = m.get(f"/api/v1/recruitment/requisitions/{org.req['id']}").json()
    assert req["status"] == "filled" and req["hired"] == 2 and req["can_cancel"] is False
    vac = m.get(f"/api/v1/recruitment/vacancies/{org.vac['id']}").json()
    assert vac["status"] == "closed"
    left = m.get(f"/api/v1/recruitment/applications/{third['id']}").json()
    assert left["stage"] == "offer" and left["can_hire"] is False
    assert set(left["allowed_moves"]) == {"rejected", "withdrawn"}
    assert m.post(f"/api/v1/recruitment/vacancies/{org.vac['id']}/status",
                  json={"action": "open"}).status_code == 422
    with system_session() as db:
        assert db.scalar(select(AuditEvent).where(AuditEvent.action == "application.hired",
                                                  AuditEvent.entity_id == first["id"]))
        assert db.scalar(select(Employee).where(Employee.employee_number == "NEW-002"))


def test_agents_cannot_reject_or_hire(org, login):
    hr = login(org.users["hr_officer"])
    a = _apply(hr, org.vac["id"])
    agent = Actor(ActorType.AGENT, None, "Screening agent", org.org.id)
    with system_session() as db:
        db.info["org_id"] = org.org.id
        with pytest.raises(Exception, match="human decision"):
            svc.move_application(db, agent, frozenset({"recruitment.manage"}), a["id"],
                                 StageMove(to_stage="rejected", note="Not a fit"))


def test_cancel_requisition_withdraws_approval(make_tenant, login):
    t = make_tenant()
    lm = login(t.users["line_manager"])
    req = lm.post("/api/v1/recruitment/requisitions", json=_req_body()).json()
    assert req["can_cancel"]
    r = lm.post(f"/api/v1/recruitment/requisitions/{req['id']}/cancel",
                json={"reason": "Team reorganised"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    hr = login(t.users["hr_manager"])
    approval = next(a for a in hr.get("/api/v1/approvals").json()["items"]
                    if a["id"] == req["approval_id"])
    assert approval["status"] == "cancelled"


def test_summary_and_candidate_search(org, login):
    hr = login(org.users["hr_officer"])
    _apply(hr, org.vac["id"])
    _apply(hr, org.vac["id"], email="grace@example.com", first="Grace", last="Hopper")
    s = hr.get("/api/v1/recruitment/summary").json()
    assert s == {"pending_requisitions": 0, "open_vacancies": 1, "active_applications": 2,
                 "offers_out": 0, "hires_this_year": 0}
    found = hr.get("/api/v1/recruitment/candidates", params={"q": "grace hopper"}).json()
    assert [c["full_name"] for c in found["items"]] == ["Grace Hopper"]
    detail = hr.get(f"/api/v1/recruitment/candidates/{found['items'][0]['id']}").json()
    assert detail["applications"][0]["vacancy"]["id"] == org.vac["id"]
    dup = hr.post("/api/v1/recruitment/candidates", json={
        "first_name": "G", "last_name": "H", "email": "GRACE@example.com"})
    assert dup.status_code == 409


def test_recruitment_is_tenant_isolated(org, make_tenant, login):
    other = make_tenant()
    c = login(other.users["hr_manager"])
    assert c.get(f"/api/v1/recruitment/vacancies/{org.vac['id']}").status_code == 404
    assert c.get("/api/v1/recruitment/requisitions").json()["total"] == 0
    assert c.post(f"/api/v1/recruitment/vacancies/{org.vac['id']}/applications", json={
        "candidate": {"first_name": "X", "last_name": "Y", "email": "x@example.com"}}
    ).status_code == 404
