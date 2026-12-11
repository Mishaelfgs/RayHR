import pytest
from sqlalchemy import select

from app.core.errors import BusinessRuleError, PermissionDeniedError
from app.database.session import system_session
from app.models import AuditEvent, DocumentContent, Employee, User
from app.models.enums import ActorType
from app.services import documents as svc
from app.services.audit import Actor
from app.services.files import content_disposition, safe_filename, validate_upload

# The ``login`` fixture re-authenticates one shared client: log in again before acting
# as a different user.

API = "/api/v1/documents"
PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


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


def up(client, title="Doc", name="doc.pdf", data=PDF, **form):
    fields = {"title": title, "category": "other", **{k: str(v) for k, v in form.items()}}
    return client.post(API, data=fields, files={"file": (name, data, "application/pdf")})


def test_upload_checks():
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename("C:\\x\\Payslip <Nov>.pdf") == "Payslip _Nov_.pdf"
    assert "filename*=UTF-8''Ren%C3%A9e%20CV.pdf" in content_disposition("Renée CV.pdf")
    assert validate_upload("a.PDF", PDF) == ("a.PDF", "application/pdf")
    for name, data in [("a.pdf", b"not a pdf"), ("a.png", PDF), ("a.txt", b"<html><script>"),
                       ("a.exe", b"MZ"), ("a.svg", b"<svg/>"), ("a.txt", b"a\x00b"),
                       ("a.docx", b"PK\x03\x04junk"), ("a.pdf", b"")]:
        with pytest.raises(BusinessRuleError):
            validate_upload(name, data)
    with pytest.raises(BusinessRuleError, match="10 MB"):
        validate_upload("big.pdf", b"%PDF-" + b"0" * (10 * 1024 * 1024))


def test_visibility(login, org):
    t = org
    e = [str(x.id) for x in t.employees]
    hr = login(t.users["hr_manager"])
    ids = {}
    for vis in ("shared", "private", "hr_only"):
        r = up(hr, title=f"E1 {vis}", visibility=vis, employee_id=e[1])
        assert r.status_code == 201, r.text
        ids[vis] = r.json()["id"]
    ids["company"] = up(hr, title="Handbook", visibility="company").json()["id"]
    assert up(hr, title="Bad", visibility="company", employee_id=e[1]).status_code == 422
    assert up(hr, title="Fake", name="x.pdf", data=b"hello").status_code == 422

    def titles(c, **params):
        return {d["title"] for d in c.get(API, params=params).json()["items"]}

    assert titles(hr, scope="all") == {"E1 shared", "E1 private", "E1 hr_only"}
    emp = login(t.users["employee"])
    assert titles(emp, scope="mine") == {"E1 shared", "E1 private"}
    assert titles(emp, scope="company") == {"Handbook"}
    assert emp.get(f"{API}/{ids['hr_only']}").status_code == 404
    assert emp.get(f"{API}/{ids['hr_only']}/download").status_code == 404
    assert emp.get(API, params={"scope": "all"}).status_code == 403
    lm = login(t.users["line_manager"])
    assert titles(lm, scope="employee", employee_id=e[1]) == {"E1 shared"}
    assert lm.get(f"{API}/{ids['private']}").status_code == 404
    # A colleague who isn't their manager sees nothing of theirs.
    with system_session() as db:
        db.get(User, t.users["line_manager"].id).employee_id = t.employees[2].id
        db.commit()
    lm = login(t.users["line_manager"])
    assert titles(lm, scope="employee", employee_id=e[1]) == set()
    assert lm.get(f"{API}/{ids['shared']}").status_code == 404


def test_download_is_an_audited_attachment(login, org):
    t = org
    hr = login(t.users["hr_manager"])
    doc = up(hr, title="Contract", name="Contrat signé.pdf", visibility="private",
             employee_id=str(t.employees[1].id)).json()
    assert doc["filename"] == "Contrat signé.pdf" and doc["size_bytes"] == len(PDF)
    emp = login(t.users["employee"])
    r = emp.get(f"{API}/{doc['id']}/download")
    assert r.status_code == 200 and r.content == PDF
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("attachment;")
    assert r.headers["cache-control"] == "private, no-store"
    with system_session() as db:
        events = db.scalars(select(AuditEvent.action).where(
            AuditEvent.organisation_id == t.org.id, AuditEvent.entity_id == doc["id"])).all()
    assert "documents.uploaded" in events and "documents.downloaded" in events


def test_self_service_uploads_and_deletion(login, org):
    t = org
    emp = login(t.users["employee"])
    r = up(emp, title="My degree", name="degree.png", data=b"\x89PNG\r\n\x1a\nxxxx")
    assert r.status_code == 201
    mine = r.json()
    assert mine["visibility"] == "shared" and mine["employee"]["id"] == str(t.employees[1].id)
    assert mine["can_delete"] is True
    assert up(emp, employee_id=str(t.employees[2].id)).status_code == 403
    assert up(emp, visibility="hr_only").status_code == 403
    assert up(emp, visibility="company").status_code == 403
    assert up(emp, requires_acknowledgement=True).status_code == 403
    hr = login(t.users["hr_manager"])
    theirs = up(hr, title="Warning", visibility="shared", employee_id=str(t.employees[1].id))
    emp = login(t.users["employee"])
    assert emp.post(f"{API}/{theirs.json()['id']}/delete",
                    json={"reason": "Don't like it"}).status_code == 403
    assert emp.post(f"{API}/{mine['id']}/delete", json={"reason": "Wrong file"}).status_code == 204
    assert emp.get(f"{API}/{mine['id']}").status_code == 404
    with system_session() as db:
        assert db.get(DocumentContent, mine["id"]) is None


def test_acknowledgements(login, org):
    t = org
    hr = login(t.users["hr_manager"])
    pol = up(hr, title="Code of conduct", visibility="company", requires_acknowledgement=True)
    pol = pol.json()
    plain = up(hr, title="Holiday calendar", visibility="company").json()
    assert up(hr, title="Notes", visibility="hr_only", employee_id=str(t.employees[1].id),
              requires_acknowledgement=True).status_code == 422
    emp = login(t.users["employee"])
    assert emp.get(f"{API}/summary").json()["to_acknowledge"] == 1
    r = emp.post(f"{API}/{pol['id']}/acknowledge")
    assert r.status_code == 200 and r.json()["acknowledged_at"] and not r.json()["can_acknowledge"]
    assert emp.post(f"{API}/{pol['id']}/acknowledge").status_code == 409
    assert emp.post(f"{API}/{plain['id']}/acknowledge").status_code == 422
    assert emp.get(f"{API}/{pol['id']}/acknowledgements").status_code == 403
    assert emp.get(f"{API}/summary").json()["to_acknowledge"] == 0
    hr = login(t.users["hr_manager"])
    st = hr.get(f"{API}/{pol['id']}/acknowledgements").json()
    assert st["total"] == 3 and st["acknowledged"] == 1
    assert st["rows"][-1]["employee"]["id"] == str(t.employees[1].id)


def test_templates_and_generation(login, org):
    t = org
    e = [str(x.id) for x in t.employees]
    hr = login(t.users["hr_manager"])
    body = ("Dear {{ employee.first_name }},\n\nThis confirms you work at {{organisation.name}} "
            "as {{employee.job_title}} since {{employee.hire_date}}, reporting to "
            "{{manager.full_name}}.\n\nHR")
    assert hr.post(f"{API}/templates", json={"name": "Bad", "category": "letter",
                                             "body": "Hi {{employee.salary}} there"}
                   ).status_code == 422
    assert hr.post(f"{API}/templates", json={"name": "Bad2", "category": "letter",
                                             "body": "Hi {{employee.first_name there"}
                   ).status_code == 422
    tpl = hr.post(f"{API}/templates", json={"name": "Employment confirmation",
                                            "category": "letter", "body": body})
    assert tpl.status_code == 201 and "manager.full_name" in tpl.json()["placeholders"]
    tid = tpl.json()["id"]
    p = hr.post(f"{API}/templates/{tid}/preview", json={"employee_id": e[1]}).json()
    assert "Dear First1," in p["text"] and "since 15 January 2024" in p["text"]
    assert "reporting to Last0" not in p["text"] and "First0 Last0" in p["text"]
    # e0 has no manager: generation stops rather than leaving a blank.
    r = hr.post(f"{API}/templates/{tid}/preview", json={"employee_id": e[0]})
    assert r.status_code == 422 and "Line manager's name" in r.json()["detail"]
    doc = hr.post(f"{API}/templates/{tid}/generate",
                  json={"employee_id": e[1], "visibility": "private",
                        "requires_acknowledgement": True})
    assert doc.status_code == 201 and doc.json()["source"] == "generated"
    assert doc.json()["template_name"] == "Employment confirmation"
    assert hr.post(f"{API}/templates/{tid}/generate", json={
        "employee_id": e[1], "visibility": "company"}).status_code == 422
    emp = login(t.users["employee"])
    assert emp.get(f"{API}/templates").status_code == 403
    got = emp.get(f"{API}/{doc.json()['id']}/download")
    assert got.content.startswith(b"%PDF-1.4") and b"Dear First1," in got.content
    assert emp.post(f"{API}/{doc.json()['id']}/acknowledge").status_code == 200
    with system_session() as db, pytest.raises(PermissionDeniedError, match="automated"):
        svc.generate(db, Actor(ActorType.AGENT, None, "agent", t.org.id), tid, employee_id=e[1],
                     title=None, visibility="private", requires_ack=False)


def test_tenant_isolation(login, org, make_tenant):
    t = org
    hr = login(t.users["hr_manager"])
    doc = up(hr, title="Handbook", visibility="company").json()
    tpl = hr.post(f"{API}/templates", json={"name": "Welcome", "category": "letter",
                                            "body": "Hello {{employee.full_name}}"}).json()
    other = make_tenant(n_employees=1)
    hr2 = login(other.users["hr_manager"])
    assert hr2.get(f"{API}/{doc['id']}").status_code == 404
    assert hr2.get(f"{API}/{doc['id']}/download").status_code == 404
    assert hr2.get(API, params={"scope": "company"}).json()["items"] == []
    assert hr2.post(f"{API}/templates/{tpl['id']}/preview",
                    json={"employee_id": str(other.employees[0].id)}).status_code == 404
    assert hr2.post(f"{API}/templates/{tpl['id']}/preview",
                    json={"employee_id": str(t.employees[0].id)}).status_code == 404
