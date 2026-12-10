from datetime import date, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.database.session import system_session
from app.models import AuditEvent, Employee
from app.models.enums import EmploymentStatus, EmploymentType
from app.services.dashboard import build_summary


def test_audit_events_are_append_only(make_tenant):
    t = make_tenant()
    with system_session() as db:
        db.execute(text(
            "INSERT INTO audit_events (id, organisation_id, actor_type, actor_label, action,"
            " category, summary, details) VALUES (gen_random_uuid(), :o, 'system', 's', 'x',"
            " 'test', 'test', '{}')"), {"o": t.org.id})
        db.commit()
        for stmt in ("UPDATE audit_events SET summary = 'tampered' WHERE organisation_id = :o",
                     "DELETE FROM audit_events WHERE organisation_id = :o"):
            with pytest.raises(DBAPIError, match="append-only"):
                db.execute(text(stmt), {"o": t.org.id})
            db.rollback()


def test_create_employee_validates_and_audits(login, make_tenant):
    t = make_tenant()
    c = login(t.users["hr_officer"])
    payload = {"employee_number": "NEW-1", "first_name": "Nadia", "last_name": "Okoro",
               "work_email": "Nadia.Okoro@example.com", "job_title": "Analyst",
               "hire_date": "2026-02-01", "department_id": str(t.department.id),
               "manager_id": str(t.employees[0].id)}
    r = c.post("/api/v1/employees", json=payload)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["work_email"] == "nadia.okoro@example.com"
    assert body["manager"]["id"] == str(t.employees[0].id)
    assert body["employment_status"] == "onboarding"
    assert c.post("/api/v1/employees", json=payload).status_code == 409
    bad = {**payload, "employee_number": "NEW-2", "work_email": "x@example.com",
           "employment_status": "terminated"}
    assert c.post("/api/v1/employees", json=bad).status_code == 422
    with system_session() as db:
        assert db.scalar(select(AuditEvent).where(AuditEvent.action == "employee.created",
                                                  AuditEvent.entity_id == body["id"]))


def test_employee_listing_search_filter_paginate(login, make_tenant):
    t = make_tenant(n_employees=7)
    c = login(t.users["employee"])
    r = c.get("/api/v1/employees", params={"page_size": 3, "page": 3}).json()
    assert r["total"] == 7 and len(r["items"]) == 1
    r = c.get("/api/v1/employees", params={"q": "last3"}).json()
    assert [e["last_name"] for e in r["items"]] == ["Last3"]
    r = c.get("/api/v1/employees", params={"sort": "employee_number", "direction": "desc"}).json()
    assert r["items"][0]["employee_number"] == "E006"
    assert c.get("/api/v1/employees", params={"sort": "password_hash"}).status_code == 422


def test_dashboard_summary_is_computed_from_data(make_tenant):
    t = make_tenant(n_employees=3)  # 3 active, hired 2024-01-15
    today = date(2026, 6, 15)
    with system_session() as db:
        common = dict(organisation_id=t.org.id, job_title="X",
                      employment_type=EmploymentType.FULL_TIME, department_id=t.department.id)
        db.add_all([
            Employee(employee_number="S1", first_name="Start", last_name="Soon",
                     work_email="s1@example.com", employment_status=EmploymentStatus.ONBOARDING,
                     hire_date=today + timedelta(days=10), **common),
            Employee(employee_number="L1", first_name="Left", last_name="Recently",
                     work_email="l1@example.com", employment_status=EmploymentStatus.TERMINATED,
                     hire_date=date(2025, 1, 1), termination_date=date(2026, 5, 20), **common),
        ])
        db.commit()
        db.info["rls_bypass"] = False
        db.info["org_id"] = t.org.id
        s = build_summary(db, t.org.id, today=today)
    o = s.overview
    assert (o.headcount, o.active, o.onboarding) == (4, 3, 1)
    assert o.exits_last_90_days == 1 and o.hires_last_90_days == 0
    may = next(p for p in s.headcount_trend if p.month == "2026-05")
    assert may.headcount == 3 and may.exits == 1
    june = s.headcount_trend[-1]
    assert june.month == "2026-06" and june.headcount == 3  # future starter not yet counted
    assert s.departments[0].department == "Engineering" and s.departments[0].count == 4
    kinds = {(e.kind, e.employee_name) for e in s.upcoming_events}
    assert ("start_date", "Start Soon") in kinds


def test_directory_search_matches_every_word_and_escapes_wildcards(login, make_tenant):
    t = make_tenant(n_employees=3)
    c = login(t.users["hr_officer"])
    e = t.employees[1]
    hits = c.get("/api/v1/employees", params={"q": f"{e.first_name} {e.last_name}"}).json()
    assert [x["id"] for x in hits["items"]] == [str(e.id)]
    assert c.get("/api/v1/employees", params={"q": f"{e.first_name} nobody"}).json()["total"] == 0
    assert c.get("/api/v1/employees", params={"q": "%"}).json()["total"] == 0
