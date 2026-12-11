from datetime import date, timedelta

from sqlalchemy import select

from app.database.session import system_session
from app.models import AuditEvent, Employee, User
from tests.conftest import PASSWORD


def test_update_employee_records_history_and_audit(login, make_tenant):
    t = make_tenant()
    emp, mgr = t.employees[1], t.employees[0]
    c = login(t.users["hr_officer"])
    r = c.patch(f"/api/v1/employees/{emp.id}", json={
        "job_title": "Senior Engineer", "manager_id": str(mgr.id),
        "effective_date": "2026-01-01"})
    assert r.status_code == 200, r.text
    assert r.json()["job_title"] == "Senior Engineer"
    hist = c.get(f"/api/v1/employees/{emp.id}/history").json()
    kinds = {h["event_type"] for h in hist}
    assert {"job_change", "manager_change"} <= kinds
    job = next(h for h in hist if h["event_type"] == "job_change")
    assert job["changes"]["job_title"] == {"from": "Engineer", "to": "Senior Engineer"}
    assert job["effective_date"] == "2026-01-01"
    reports = c.get(f"/api/v1/employees/{mgr.id}/reports").json()
    assert [x["id"] for x in reports] == [str(emp.id)]
    with system_session() as db:
        ev = db.scalar(select(AuditEvent).where(AuditEvent.action == "employee.updated",
                                                AuditEvent.entity_id == emp.id))
    assert ev.details["changes"]["job_title"]["to"] == "Senior Engineer"


def test_sensitive_changes_are_permissioned_and_not_logged_in_clear(login, make_tenant):
    t = make_tenant()
    emp = t.employees[0]
    # Line manager has no employees.write at all
    assert login(t.users["line_manager"]).patch(
        f"/api/v1/employees/{emp.id}", json={"phone": "+44 2"}).status_code == 403
    c = login(t.users["hr_officer"])
    assert c.patch(f"/api/v1/employees/{emp.id}",
                   json={"phone": "+44 7000 000000"}).status_code == 200
    with system_session() as db:
        ev = db.scalar(select(AuditEvent).where(AuditEvent.action == "employee.updated",
                                                AuditEvent.entity_id == emp.id))
    assert ev.details["changes"]["phone"] == "changed"
    assert "7000" not in str(ev.details)


def test_update_rejects_cycles_bad_refs_and_termination_status(login, make_tenant):
    a, b = make_tenant(), make_tenant()
    e0, e1 = a.employees[0], a.employees[1]
    c = login(a.users["hr_officer"])
    assert c.patch(f"/api/v1/employees/{e1.id}", json={"manager_id": str(e0.id)}).status_code == 200
    r = c.patch(f"/api/v1/employees/{e0.id}", json={"manager_id": str(e1.id)})
    assert r.status_code == 422 and "loop" in r.json()["detail"]
    assert c.patch(f"/api/v1/employees/{e0.id}",
                   json={"department_id": str(b.department.id)}).status_code == 422
    assert c.patch(f"/api/v1/employees/{e0.id}",
                   json={"employment_status": "terminated"}).status_code == 422
    assert c.patch(f"/api/v1/employees/{e0.id}", json={"job_title": None}).status_code == 422
    assert c.patch(f"/api/v1/employees/{b.employees[0].id}",
                   json={"job_title": "X"}).status_code == 404


def test_termination_requires_approval_then_ends_employment(login, make_tenant):
    t = make_tenant()
    emp = t.employees[1]
    with system_session() as db:  # give the leaver a login, to check it is revoked
        u = db.get(User, t.users["employee"].id)
        u.employee_id = emp.id
        db.commit()
    c = login(t.users["hr_officer"])
    r = c.post(f"/api/v1/employees/{emp.id}/termination",
               json={"termination_date": date.today().isoformat(), "reason": "Resigned"})
    assert r.status_code == 202, r.text
    approval = r.json()
    assert approval["risk_level"] == "high" and approval["status"] == "pending"
    # Still employed until a person decides
    assert c.get(f"/api/v1/employees/{emp.id}").json()["employment_status"] == "active"
    # Duplicate request refused; more than a year ahead refused; HR officer cannot decide
    # high risk
    assert c.post(f"/api/v1/employees/{emp.id}/termination",
                  json={"termination_date": date.today().isoformat(),
                        "reason": "again"}).status_code == 409
    assert c.post(f"/api/v1/employees/{t.employees[2].id}/termination",
                  json={"termination_date": (date.today() + timedelta(days=400)).isoformat(),
                        "reason": "Future"}).status_code == 422
    assert c.post(f"/api/v1/approvals/{approval['id']}/decision",
                  json={"decision": "approve"}).status_code == 403
    login(t.users["employee"])  # leaver can still sign in before the decision
    m = login(t.users["hr_manager"])
    r = m.post(f"/api/v1/approvals/{approval['id']}/decision", json={"decision": "approve"})
    assert r.status_code == 200, r.text
    body = m.get(f"/api/v1/employees/{emp.id}").json()
    assert body["employment_status"] == "terminated"
    assert body["termination_date"] == date.today().isoformat()
    assert "terminated" in {h["event_type"] for h in
                            m.get(f"/api/v1/employees/{emp.id}/history").json()}
    # Account revoked, record read-only
    m.cookies.clear()
    r = m.post("/api/v1/auth/login",
               json={"email": t.users["employee"].email, "password": PASSWORD})
    assert r.status_code == 401
    m = login(t.users["hr_manager"])
    assert m.patch(f"/api/v1/employees/{emp.id}", json={"job_title": "X"}).status_code == 422


def test_rejected_termination_changes_nothing(login, make_tenant):
    t = make_tenant()
    emp = t.employees[0]
    aid = login(t.users["hr_officer"]).post(
        f"/api/v1/employees/{emp.id}/termination",
        json={"termination_date": date.today().isoformat(), "reason": "Restructure"}).json()["id"]
    m = login(t.users["hr_manager"])
    assert m.post(f"/api/v1/approvals/{aid}/decision",
                  json={"decision": "reject", "note": "Not agreed"}).status_code == 200
    with system_session() as db:
        assert db.get(Employee, emp.id).employment_status.value == "active"


def test_employee_role_cannot_request_termination(login, make_tenant):
    t = make_tenant()
    r = login(t.users["line_manager"]).post(
        f"/api/v1/employees/{t.employees[0].id}/termination",
        json={"termination_date": date.today().isoformat(), "reason": "x" * 5})
    assert r.status_code == 403


def test_emergency_contacts_are_sensitive(login, make_tenant):
    t = make_tenant()
    emp = t.employees[0]
    url = f"/api/v1/employees/{emp.id}/emergency-contacts"
    assert login(t.users["employee"]).get(url).status_code == 403
    c = login(t.users["hr_officer"])
    first = c.post(url, json={"name": "Ada", "relationship": "Sister", "phone": "+44 1",
                              "is_primary": True}).json()
    second = c.post(url, json={"name": "Bo", "relationship": "Partner", "phone": "+44 2",
                               "is_primary": True}).json()
    listed = c.get(url).json()
    assert [x["name"] for x in listed] == ["Bo", "Ada"]  # only one primary, listed first
    assert next(x for x in listed if x["id"] == first["id"])["is_primary"] is False
    r = c.put(f"{url}/{second['id']}", json={"name": "Bo B", "relationship": "Partner",
                                             "phone": "+44 3", "is_primary": True})
    assert r.status_code == 200 and r.json()["name"] == "Bo B"
    assert c.delete(f"{url}/{first['id']}").status_code == 204
    assert len(c.get(url).json()) == 1


def test_positions_and_department_updates(login, make_tenant):
    t = make_tenant()
    c = login(t.users["hr_manager"])
    p = c.post("/api/v1/positions", json={"title": "Engineer", "code": "ENG-01",
                                          "department_id": str(t.department.id),
                                          "budgeted_headcount": 4})
    assert p.status_code == 201, p.text
    pid = p.json()["id"]
    c.patch(f"/api/v1/employees/{t.employees[0].id}", json={"position_id": pid})
    pos = next(x for x in c.get("/api/v1/positions").json() if x["id"] == pid)
    assert pos["filled"] == 1 and pos["budgeted_headcount"] == 4
    assert c.patch(f"/api/v1/positions/{pid}",
                   json={"budgeted_headcount": 2}).json()["budgeted_headcount"] == 2
    assert c.post("/api/v1/positions", json={"title": "Dup", "code": "ENG-01"}).status_code == 409
    child = c.post("/api/v1/departments", json={"name": "Platform", "code": "PLAT",
                                                "parent_id": str(t.department.id)}).json()
    r = c.patch(f"/api/v1/departments/{t.department.id}", json={"parent_id": child["id"]})
    assert r.status_code == 422
    r = c.patch(f"/api/v1/departments/{t.department.id}",
                json={"head_employee_id": str(t.employees[0].id), "description": "Builds"})
    assert r.status_code == 200 and r.json()["head_employee_id"] == str(t.employees[0].id)
    assert login(t.users["hr_officer"]).post(
        "/api/v1/positions", json={"title": "X", "code": "X-1"}).status_code == 403
