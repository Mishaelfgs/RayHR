import pytest

NEW_EMPLOYEE = {
    "employee_number": "N-1", "first_name": "New", "last_name": "Hire",
    "work_email": "new.hire@example.com", "job_title": "Analyst", "hire_date": "2026-01-05",
}


@pytest.mark.parametrize("role,expected", [
    ("org_admin", 201), ("hr_manager", 201), ("hr_officer", 201),
    ("line_manager", 403), ("employee", 403),
])
def test_create_employee_requires_employees_write(login, make_tenant, role, expected):
    t = make_tenant()
    c = login(t.users[role])
    payload = {**NEW_EMPLOYEE, "employee_number": f"N-{role}",
               "work_email": f"{role}@example.com"}
    assert c.post("/api/v1/employees", json=payload).status_code == expected


def test_sensitive_fields_only_for_permitted_roles(login, make_tenant):
    t = make_tenant()
    emp_id = t.employees[0].id
    c = login(t.users["employee"])
    body = c.get(f"/api/v1/employees/{emp_id}").json()
    assert "date_of_birth" not in body and "personal_email" not in body and "phone" not in body
    listing = c.get("/api/v1/employees").json()["items"][0]
    assert "date_of_birth" not in listing
    c = login(t.users["hr_officer"])
    body = c.get(f"/api/v1/employees/{emp_id}").json()
    assert body["date_of_birth"] == "1990-05-01" and body["personal_email"]


@pytest.mark.parametrize("path", ["/api/v1/activity", "/api/v1/dashboard/summary",
                                  "/api/v1/approvals"])
def test_employee_role_cannot_read_governance_data(login, make_tenant, path):
    t = make_tenant()
    assert login(t.users["employee"]).get(path).status_code == 403


def test_agent_commands_require_permission_and_report_unavailable(login, make_tenant):
    t = make_tenant()
    r = login(t.users["employee"]).post("/api/v1/agents/commands", json={"instruction": "hi"})
    assert r.status_code == 403
    r = login(t.users["hr_officer"]).post("/api/v1/agents/commands",
                                          json={"instruction": "Show leave requests"})
    # No simulated agent output: the endpoint says plainly that AI is not available.
    assert r.status_code == 503 and r.json()["code"] == "ai_unavailable"
