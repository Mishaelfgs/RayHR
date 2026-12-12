import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import ProgrammingError

from app.database.session import SessionLocal
from app.models import Department, Employee


def test_api_cannot_read_other_tenant_records(login, make_tenant):
    a, b = make_tenant(), make_tenant()
    c = login(a.users["org_admin"])
    assert c.get(f"/api/v1/employees/{b.employees[0].id}").status_code == 404
    ids = {e["id"] for e in c.get("/api/v1/employees?page_size=100").json()["items"]}
    assert ids == {str(e.id) for e in a.employees}
    assert all(d["id"] != str(b.department.id) for d in c.get("/api/v1/departments").json())
    hits = c.get("/api/v1/search", params={"q": "first"}).json()
    assert {h["id"] for h in hits if h["type"] == "employee"} <= {str(e.id) for e in a.employees}


def test_cannot_reference_other_tenant_entities_on_create(login, make_tenant):
    a, b = make_tenant(), make_tenant()
    c = login(a.users["hr_officer"])
    r = c.post("/api/v1/employees", json={
        "employee_number": "X-1", "first_name": "A", "last_name": "B",
        "work_email": "ab@example.com", "job_title": "T", "hire_date": "2026-01-01",
        "department_id": str(b.department.id),
    })
    assert r.status_code == 422


def test_rls_hides_rows_without_tenant_context(make_tenant):
    make_tenant()
    with SessionLocal() as db:  # no org_id, no bypass
        assert db.scalar(select(func.count()).select_from(Employee)) == 0
        assert db.scalar(select(func.count()).select_from(Department)) == 0


def test_rls_scopes_raw_queries_to_current_org(make_tenant):
    a, b = make_tenant(n_employees=2), make_tenant(n_employees=5)
    with SessionLocal() as db:
        db.info["org_id"] = a.org.id
        # Deliberately "forget" the organisation filter: RLS still isolates.
        orgs = set(db.scalars(text("SELECT organisation_id FROM employees")))
        assert orgs == {a.org.id}
        assert db.get(Employee, b.employees[0].id) is None


def test_rls_blocks_writes_into_another_tenant(make_tenant):
    a, b = make_tenant(), make_tenant()
    with SessionLocal() as db:
        db.info["org_id"] = a.org.id
        db.add(Department(id=uuid.uuid4(), organisation_id=b.org.id, name="Evil", code="EVIL"))
        with pytest.raises(ProgrammingError, match="row-level security"):
            db.flush()


def test_every_tenant_table_has_forced_row_level_security():
    """A new table with an organisation_id must get the tenant_isolation policy too."""
    with SessionLocal() as db:
        missing = db.scalars(text(
            "SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid "
            "AND a.attname = 'organisation_id' AND NOT a.attisdropped "
            "WHERE c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace "
            "AND NOT (c.relrowsecurity AND c.relforcerowsecurity AND EXISTS ("
            "  SELECT 1 FROM pg_policy p WHERE p.polrelid = c.oid "
            "  AND p.polname = 'tenant_isolation'))")).all()
        tables = db.scalar(text(
            "SELECT count(*) FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
            "WHERE a.attname = 'organisation_id' AND c.relkind = 'r' "
            "AND c.relnamespace = 'public'::regnamespace"))
    assert tables > 30 and missing == []
