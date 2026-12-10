from datetime import date, timedelta

import pytest

from app.database.session import system_session
from app.models import Employee, User


def _next_window(weeks_ahead: int = 2, length: int = 3) -> tuple[date, date]:
    """A Monday-based weekday window in the future that does not cross a year boundary."""
    d = date.today() + timedelta(weeks=weeks_ahead)
    d += timedelta(days=(7 - d.weekday()) % 7)
    while (d + timedelta(days=length - 1)).year != d.year:
        d += timedelta(days=7)
    return d, d + timedelta(days=length - 1)


@pytest.fixture
def org(make_tenant, login):
    """Tenant with: manager = employees[0]; employee = employees[1] reporting to them;
    HR officer = employees[2]. One annual leave type (20 days) and one unlimited type."""
    t = make_tenant(n_employees=4)
    with system_session() as db:
        db.get(Employee, t.employees[1].id).manager_id = t.employees[0].id
        db.get(Employee, t.employees[3].id).manager_id = t.employees[2].id
        db.get(User, t.users["line_manager"].id).employee_id = t.employees[0].id
        db.get(User, t.users["employee"].id).employee_id = t.employees[1].id
        db.get(User, t.users["hr_officer"].id).employee_id = t.employees[2].id
        db.commit()
    hr = login(t.users["hr_manager"])
    t.annual = hr.post("/api/v1/leave/types", json={
        "code": "AL", "name": "Annual leave", "annual_entitlement_days": 20}).json()
    t.unpaid = hr.post("/api/v1/leave/types", json={
        "code": "UNP", "name": "Unpaid leave", "annual_entitlement_days": 0,
        "tracks_balance": False, "is_paid": False}).json()
    return t


def test_preview_then_request_routes_to_line_manager(org, login):
    start, end = _next_window()
    c = login(org.users["employee"])
    body = {"leave_type_id": org.annual["id"], "start_date": start.isoformat(),
            "end_date": end.isoformat(), "reason": "Family visit"}
    p = c.post("/api/v1/leave/requests/preview", json=body).json()
    assert p["days"] == 3 and p["balance_before"] == 20 and p["balance_after"] == 17
    assert p["approver"]["id"] == str(org.users["line_manager"].id) and p["problems"] == []
    r = c.post("/api/v1/leave/requests", json=body)
    assert r.status_code == 201, r.text
    req = r.json()
    assert req["status"] == "pending" and req["days"] == 3 and req["can_cancel"]
    bal = {b["leave_type"]["code"]: b for b in c.get(
        "/api/v1/leave/balances", params={"year": start.year}).json()}["AL"]
    assert (bal["entitlement"], bal["pending"], bal["available"]) == (20, 3, 17)

    # HR officer (not the assignee, no escalation permission) cannot decide
    hr = login(org.users["hr_officer"])
    assert hr.post(f"/api/v1/approvals/{req['approval_id']}/decision",
                   json={"decision": "approve"}).status_code == 403
    m = login(org.users["line_manager"])
    pending = m.get("/api/v1/approvals", params={"status": "pending"}).json()["items"]
    assert any(a["id"] == req["approval_id"] and a["can_decide"] for a in pending)
    assert m.post(f"/api/v1/approvals/{req['approval_id']}/decision",
                  json={"decision": "approve"}).status_code == 200
    bal = {b["leave_type"]["code"]: b for b in m.get(
        "/api/v1/leave/balances", params={"employee_id": str(org.employees[1].id),
                                          "year": start.year}).json()}["AL"]
    assert (bal["taken"], bal["pending"], bal["available"]) == (3, 0, 17)


def test_holidays_overlaps_and_insufficient_balance(org, login):
    start, end = _next_window(weeks_ahead=3, length=5)
    hr = login(org.users["hr_manager"])
    assert hr.post("/api/v1/leave/holidays", json={"holiday_date": start.isoformat(),
                                                   "name": "Founders' Day"}).status_code == 201
    c = login(org.users["employee"])
    body = {"leave_type_id": org.annual["id"], "start_date": start.isoformat(),
            "end_date": end.isoformat()}
    p = c.post("/api/v1/leave/requests/preview", json=body).json()
    assert p["days"] == 4 and p["excluded_holidays"][0]["name"] == "Founders' Day"
    assert c.post("/api/v1/leave/requests", json=body).status_code == 201
    r = c.post("/api/v1/leave/requests", json=body)
    assert r.status_code == 422 and "Overlaps" in r.json()["detail"]
    s2, e2 = _next_window(weeks_ahead=8, length=5)
    big = {**body, "start_date": s2.isoformat(),
           "end_date": (s2 + timedelta(days=27)).isoformat()}
    if (s2 + timedelta(days=27)).year == s2.year:
        r = c.post("/api/v1/leave/requests", json=big)
        assert r.status_code == 422 and "Insufficient" in r.json()["detail"]
    weekend = s2 - timedelta(days=2)  # Saturday
    r = c.post("/api/v1/leave/requests", json={**body, "start_date": weekend.isoformat(),
                                               "end_date": weekend.isoformat()})
    assert r.status_code == 422 and "no working days" in r.json()["detail"]


def test_half_day_unlimited_and_validation(org, login):
    start, _ = _next_window(weeks_ahead=5)
    c = login(org.users["employee"])
    r = c.post("/api/v1/leave/requests", json={
        "leave_type_id": org.unpaid["id"], "start_date": start.isoformat(),
        "end_date": start.isoformat(), "half_day": True})
    assert r.status_code == 201 and r.json()["days"] == 0.5
    bad = c.post("/api/v1/leave/requests", json={
        "leave_type_id": org.annual["id"], "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=1)).isoformat(), "half_day": True})
    assert bad.status_code == 422
    cross = c.post("/api/v1/leave/requests", json={
        "leave_type_id": org.annual["id"], "start_date": f"{start.year}-12-30",
        "end_date": f"{start.year + 1}-01-02"})
    assert cross.status_code == 422


def test_scope_permissions_and_on_behalf(org, login):
    start, end = _next_window(weeks_ahead=6)
    body = {"leave_type_id": org.annual["id"], "start_date": start.isoformat(),
            "end_date": end.isoformat()}
    emp = login(org.users["employee"])
    # Employees cannot book for others or see others' balances
    assert emp.post("/api/v1/leave/requests", json={
        **body, "employee_id": str(org.employees[3].id)}).status_code == 403
    assert emp.get("/api/v1/leave/balances",
                   params={"employee_id": str(org.employees[3].id)}).status_code == 404
    # HR books for employees[3] (manager = HR officer's employee) on their behalf
    hr = login(org.users["hr_manager"])
    r = hr.post("/api/v1/leave/requests", json={**body, "employee_id": str(org.employees[3].id)})
    assert r.status_code == 201
    # The line manager sees their report's requests but not employees[3]'s
    emp_req = login(org.users["employee"]).post("/api/v1/leave/requests", json=body).json()
    m = login(org.users["line_manager"])
    seen = {x["id"] for x in m.get("/api/v1/leave/requests").json()["items"]}
    assert emp_req["id"] in seen and r.json()["id"] not in seen
    assert len(login(org.users["hr_manager"]).get(
        "/api/v1/leave/requests").json()["items"]) == 2
    # Users without a linked employee record get a clear error
    r = login(org.users["org_admin"]).post("/api/v1/leave/requests", json=body)
    assert r.status_code == 422 and "not linked" in r.json()["detail"]


def test_cancel_pending_restores_balance_and_withdraws_approval(org, login):
    start, end = _next_window(weeks_ahead=7)
    c = login(org.users["employee"])
    req = c.post("/api/v1/leave/requests", json={
        "leave_type_id": org.annual["id"], "start_date": start.isoformat(),
        "end_date": end.isoformat()}).json()
    r = c.post(f"/api/v1/leave/requests/{req['id']}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    bal = {b["leave_type"]["code"]: b for b in c.get(
        "/api/v1/leave/balances", params={"year": start.year}).json()}["AL"]
    assert bal["available"] == 20
    m = login(org.users["line_manager"])
    approval = next(a for a in m.get("/api/v1/approvals").json()["items"]
                    if a["id"] == req["approval_id"])
    assert approval["status"] == "cancelled" and approval["can_decide"] is False
    assert m.post(f"/api/v1/leave/requests/{req['id']}/cancel").status_code == 422


def test_rejection_and_adjustments(org, login):
    start, end = _next_window(weeks_ahead=9)
    c = login(org.users["employee"])
    req = c.post("/api/v1/leave/requests", json={
        "leave_type_id": org.annual["id"], "start_date": start.isoformat(),
        "end_date": end.isoformat()}).json()
    m = login(org.users["line_manager"])
    assert m.post(f"/api/v1/approvals/{req['approval_id']}/decision",
                  json={"decision": "reject", "note": "Release week"}).status_code == 200
    mine = login(org.users["employee"]).get("/api/v1/leave/requests").json()["items"][0]
    assert mine["status"] == "rejected" and mine["decision_note"] == "Release week"
    hr = login(org.users["hr_manager"])
    r = hr.post("/api/v1/leave/adjustments", json={
        "employee_id": str(org.employees[1].id), "leave_type_id": org.annual["id"],
        "year": start.year, "days": 2.5, "reason": "Carry-over from last year"})
    assert r.status_code == 201
    bal = {b["leave_type"]["code"]: b for b in hr.get(
        "/api/v1/leave/balances", params={"employee_id": str(org.employees[1].id),
                                          "year": start.year}).json()}["AL"]
    assert bal["adjustments"] == 2.5 and bal["available"] == 22.5
    assert login(org.users["employee"]).post("/api/v1/leave/adjustments", json={
        "employee_id": str(org.employees[1].id), "leave_type_id": org.annual["id"],
        "year": start.year, "days": 5, "reason": "Give me more"}).status_code == 403


def test_termination_cancels_future_leave(org, login):
    start, end = _next_window(weeks_ahead=4)
    req = login(org.users["employee"]).post("/api/v1/leave/requests", json={
        "leave_type_id": org.annual["id"], "start_date": start.isoformat(),
        "end_date": end.isoformat()}).json()
    aid = login(org.users["hr_officer"]).post(
        f"/api/v1/employees/{org.employees[1].id}/termination",
        json={"termination_date": date.today().isoformat(), "reason": "Resigned"}).json()["id"]
    hr = login(org.users["hr_manager"])
    assert hr.post(f"/api/v1/approvals/{aid}/decision",
                   json={"decision": "approve"}).status_code == 200
    item = next(x for x in hr.get("/api/v1/leave/requests").json()["items"]
                if x["id"] == req["id"])
    assert item["status"] == "cancelled"


def test_leave_is_tenant_isolated(org, make_tenant, login):
    other = make_tenant()
    c = login(other.users["hr_manager"])
    assert c.get("/api/v1/leave/types").json() == []
    assert c.get("/api/v1/leave/requests").json()["total"] == 0
    r = c.post("/api/v1/leave/requests", json={
        "employee_id": str(org.employees[1].id), "leave_type_id": org.annual["id"],
        "start_date": "2026-03-02", "end_date": "2026-03-02"})
    assert r.status_code == 404
