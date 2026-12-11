"""User and role administration, password links and own-password changes."""

import uuid

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.database.session import system_session
from app.models import AccountToken, AuditEvent, EmailMessage, Role, User
from app.services import email as email_svc
from tests.conftest import PASSWORD

STRONG = "Plum-Orchard-Lantern-42"


@pytest.fixture
def log_email():
    s = get_settings()
    before = s.email_backend
    s.email_backend = "log"
    yield
    s.email_backend = before


def _role_id(tenant, key: str) -> str:
    with system_session() as db:
        return str(db.scalar(select(Role.id).where(Role.organisation_id == tenant.org.id,
                                                   Role.key == key)))


def _token(link: str) -> str:
    assert "/set-password#token=" in link
    return link.split("#token=", 1)[1]


def _invite(c, tenant, email=None, role="employee", **extra):
    email = email or f"new-{uuid.uuid4().hex[:6]}@example.com"
    r = c.post("/api/v1/users", json={"email": email, "full_name": "Nia Okafor",
                                      "role_ids": [_role_id(tenant, role)], **extra})
    assert r.status_code == 201, r.text
    return r.json()


def test_invite_accept_and_single_use(make_tenant, login, client, log_email):
    t = make_tenant()
    c = login(t.users["org_admin"])
    body = _invite(c, t, email="Nia.Okafor@Example.com ")
    user = body["user"]
    assert user["email"] == "nia.okafor@example.com"
    assert user["status"] == "invited" and user["pending_link"]["purpose"] == "invite"
    assert body["email_status"] == "queued"
    raw = _token(body["link"])

    with system_session() as db:  # only the hash is stored
        tok = db.scalar(select(AccountToken).where(AccountToken.user_id == uuid.UUID(user["id"])))
        assert raw not in tok.token_hash and len(tok.token_hash) == 64
        audit = db.scalar(select(AuditEvent).where(AuditEvent.entity_id == tok.user_id,
                                                   AuditEvent.action == "user.invited"))
        assert audit is not None

    client.cookies.clear()
    r = client.post("/api/v1/auth/password-link/inspect", json={"token": raw})
    assert r.status_code == 200 and r.json()["full_name"] == "Nia Okafor"
    # An invited person can't sign in before choosing a password.
    r = client.post("/api/v1/auth/login", json={"email": "nia.okafor@example.com",
                                                "password": "anything"})
    assert r.status_code == 401
    r = client.post("/api/v1/auth/password-link/use", json={"token": raw, "password": "short"})
    assert r.status_code == 422 and r.json()["code"] == "weak_password"
    r = client.post("/api/v1/auth/password-link/use",
                    json={"token": raw, "password": "nia.okafor-secret-1"})
    assert r.status_code == 422  # contains the email's local part
    r = client.post("/api/v1/auth/password-link/use", json={"token": raw, "password": STRONG})
    assert r.status_code == 200, r.text
    assert client.get("/api/v1/auth/me").json()["email"] == "nia.okafor@example.com"
    # The link worked once.
    client.cookies.clear()
    r = client.post("/api/v1/auth/password-link/use", json={"token": raw, "password": STRONG})
    assert r.status_code == 410
    r = client.post("/api/v1/auth/login", json={"email": "nia.okafor@example.com",
                                                "password": STRONG})
    assert r.status_code == 200


def test_public_link_endpoints_need_csrf_and_reject_junk(client):
    del client.headers["X-Requested-With"]
    r = client.post("/api/v1/auth/password-link/inspect", json={"token": "x" * 40})
    assert r.status_code == 403
    client.headers["X-Requested-With"] = "RayHR"
    r = client.post("/api/v1/auth/password-link/inspect", json={"token": "x" * 40})
    assert r.status_code == 410


def test_new_link_revokes_old_and_reset_ends_sessions(make_tenant, login, client, log_email):
    t = make_tenant()
    target = t.users["employee"]
    admin = login(t.users["org_admin"])
    first = admin.post(f"/api/v1/users/{target.id}/password-link").json()
    assert first["purpose"] == "reset"
    second = admin.post(f"/api/v1/users/{target.id}/password-link").json()

    c = login(target)  # the old password still works until a new one is set
    client.cookies.clear()
    r = client.post("/api/v1/auth/password-link/use",
                    json={"token": _token(first["link"]), "password": STRONG})
    assert r.status_code == 410
    old_cookie = None
    c = login(target)
    old_cookie = c.cookies.get(get_settings().auth_cookie_name)
    client.cookies.clear()
    r = client.post("/api/v1/auth/password-link/use",
                    json={"token": _token(second["link"]), "password": STRONG})
    assert r.status_code == 200
    client.cookies.clear()
    client.cookies.set(get_settings().auth_cookie_name, old_cookie)
    assert client.get("/api/v1/auth/me").status_code == 401  # other sessions ended


def test_cancel_link(make_tenant, login, client):
    t = make_tenant()
    admin = login(t.users["org_admin"])
    body = _invite(admin, t)
    r = admin.delete(f"/api/v1/users/{body['user']['id']}/password-link")
    assert r.status_code == 200 and r.json()["pending_link"] is None
    client.cookies.clear()
    r = client.post("/api/v1/auth/password-link/inspect", json={"token": _token(body["link"])})
    assert r.status_code == 410


def test_deactivate_ends_sessions_and_reactivate(make_tenant, login, client):
    t = make_tenant()
    target = t.users["line_manager"]
    c = login(target)
    cookie = c.cookies.get(get_settings().auth_cookie_name)
    admin = login(t.users["org_admin"])
    r = admin.post(f"/api/v1/users/{target.id}/deactivate")
    assert r.status_code == 200 and r.json()["status"] == "deactivated"
    r = admin.get("/api/v1/users", params={"status": "deactivated"})
    assert [u["id"] for u in r.json()["items"]] == [str(target.id)]

    client.cookies.clear()
    client.cookies.set(get_settings().auth_cookie_name, cookie)
    assert client.get("/api/v1/auth/me").status_code == 401
    client.cookies.clear()
    r = client.post("/api/v1/auth/login", json={"email": target.email, "password": PASSWORD})
    assert r.status_code == 401

    admin = login(t.users["org_admin"])
    assert admin.post(f"/api/v1/users/{target.id}/reactivate").json()["status"] == "active"
    login(target)


def test_self_protection(make_tenant, login):
    t = make_tenant()
    me = t.users["org_admin"]
    c = login(me)
    r = c.post(f"/api/v1/users/{me.id}/deactivate")
    assert r.status_code == 422 and r.json()["code"] == "self_change"
    r = c.patch(f"/api/v1/users/{me.id}", json={"role_ids": [_role_id(t, "employee")]})
    assert r.status_code == 422 and r.json()["code"] == "self_change"
    r = c.patch(f"/api/v1/users/{me.id}", json={"full_name": "Renamed Admin"})
    assert r.status_code == 200 and r.json()["full_name"] == "Renamed Admin"


def test_no_privilege_escalation(make_tenant, login):
    t = make_tenant()
    admin = login(t.users["org_admin"])
    r = admin.post("/api/v1/roles", json={
        "name": "Account desk", "description": "Invites staff",
        "permission_codes": ["users.read", "users.manage", "organisation.read"]})
    assert r.status_code == 201, r.text
    desk = r.json()
    officer = t.users["hr_officer"]
    r = admin.patch(f"/api/v1/users/{officer.id}", json={"role_ids": [desk["id"]]})
    assert r.status_code == 200

    c = login(officer)
    # Can give roles within their own permissions...
    r = c.post("/api/v1/roles", json={"name": "Reader", "permission_codes": ["users.read"]})
    assert r.status_code == 201
    reader = r.json()["id"]
    r = c.post("/api/v1/users", json={"email": f"r-{uuid.uuid4().hex[:6]}@example.com",
                                      "full_name": "Ray Reader", "role_ids": [reader]})
    assert r.status_code == 201
    # ...but not roles or permissions beyond them.
    for role in ("employee", "org_admin"):
        r = c.post("/api/v1/users", json={"email": f"x-{uuid.uuid4().hex[:6]}@example.com",
                                          "full_name": "X", "role_ids": [_role_id(t, role)]})
        assert r.status_code == 403 and r.json()["code"] == "escalation", role
    r = c.post("/api/v1/roles", json={"name": "Sneaky",
                                      "permission_codes": ["users.manage", "audit.read"]})
    assert r.status_code == 403
    # Nor touch accounts that hold more than they do.
    for target in (t.users["org_admin"], t.users["employee"]):
        assert c.post(f"/api/v1/users/{target.id}/deactivate").status_code == 403
        assert c.post(f"/api/v1/users/{target.id}/password-link").status_code == 403
    # Nor widen their own role.
    r = c.patch(f"/api/v1/roles/{desk['id']}",
                json={"permission_codes": ["users.read", "users.manage", "audit.read"]})
    assert r.status_code in (403, 422)


def test_roles_lifecycle(make_tenant, login):
    t = make_tenant()
    admin = login(t.users["org_admin"])
    roles = admin.get("/api/v1/roles").json()
    system = next(r for r in roles if r["key"] == "employee")
    assert system["is_system"] and not system["editable"] and system["active_users"] == 1
    assert admin.patch(f"/api/v1/roles/{system['id']}",
                       json={"name": "Staff"}).status_code == 422
    assert admin.delete(f"/api/v1/roles/{system['id']}").status_code == 422
    perms = admin.get("/api/v1/roles/permissions").json()
    assert any(p["code"] == "users.manage" for p in perms)

    r = admin.post("/api/v1/roles", json={"name": "Payroll clerk",
                                          "permission_codes": ["employees.read"]})
    role = r.json()
    assert role["key"] == "payroll_clerk" and role["editable"]
    assert admin.post("/api/v1/roles", json={"name": "payroll CLERK",
                                             "permission_codes": ["employees.read"]}
                      ).status_code == 409
    r = admin.patch(f"/api/v1/roles/{role['id']}",
                    json={"permission_codes": ["employees.read", "departments.read"]})
    assert r.json()["permissions"] == ["departments.read", "employees.read"]
    emp = t.users["employee"]
    admin.patch(f"/api/v1/users/{emp.id}", json={"role_ids": [role["id"]]})
    # Permission changes apply on the person's next request.
    c = login(emp)
    assert c.get("/api/v1/auth/me").json()["permissions"] == ["departments.read",
                                                              "employees.read"]
    admin = login(t.users["org_admin"])
    r = admin.delete(f"/api/v1/roles/{role['id']}")
    assert r.status_code == 422 and r.json()["code"] == "role_in_use"
    admin.patch(f"/api/v1/users/{emp.id}", json={"role_ids": [system["id"]]})
    assert admin.delete(f"/api/v1/roles/{role['id']}").status_code == 204


def test_read_only_and_employee_access(make_tenant, login):
    t = make_tenant()
    hr = login(t.users["hr_manager"])  # users.read without users.manage
    assert hr.get("/api/v1/users").status_code == 200
    assert hr.get("/api/v1/roles").json()[0]["reason_locked"]
    r = hr.post("/api/v1/users", json={"email": "a@example.com", "full_name": "A",
                                       "role_ids": [_role_id(t, "employee")]})
    assert r.status_code == 403
    emp = login(t.users["employee"])
    assert emp.get("/api/v1/users").status_code == 403
    assert emp.get("/api/v1/roles").status_code == 403


def test_tenant_isolation_and_employee_link(make_tenant, login):
    a, b = make_tenant(), make_tenant()
    admin_b = login(b.users["org_admin"])
    assert admin_b.get(f"/api/v1/users/{a.users['employee'].id}").status_code == 404
    r = admin_b.post("/api/v1/users", json={"email": "z@example.com", "full_name": "Z",
                                            "role_ids": [_role_id(a, "employee")]})
    assert r.status_code == 404
    r = admin_b.patch(f"/api/v1/users/{b.users['employee'].id}",
                      json={"employee_id": str(a.employees[0].id)})
    assert r.status_code == 404
    # An email used in another organisation is refused without saying where.
    r = admin_b.post("/api/v1/users", json={"email": a.users["employee"].email,
                                            "full_name": "Dup",
                                            "role_ids": [_role_id(b, "employee")]})
    assert r.status_code == 409 and "Org" not in r.json()["detail"]

    emp0 = str(b.employees[0].id)
    r = admin_b.patch(f"/api/v1/users/{b.users['employee'].id}", json={"employee_id": emp0})
    assert r.status_code == 200 and r.json()["employee"]["id"] == emp0
    r = admin_b.patch(f"/api/v1/users/{b.users['line_manager'].id}", json={"employee_id": emp0})
    assert r.status_code == 409
    r = admin_b.patch(f"/api/v1/users/{b.users['employee'].id}", json={"employee_id": None})
    assert r.json()["employee"] is None


def test_change_own_password(make_tenant, login, client):
    t = make_tenant()
    me = t.users["employee"]
    c = login(me)
    old = c.cookies.get(get_settings().auth_cookie_name)
    r = c.post("/api/v1/auth/me/password",
               json={"current_password": "wrong", "new_password": STRONG})
    assert r.status_code == 422 and r.json()["code"] == "wrong_password"
    r = c.post("/api/v1/auth/me/password",
               json={"current_password": PASSWORD, "new_password": "aaaaaaaaaaaaaaa"})
    assert r.status_code == 422 and r.json()["code"] == "weak_password"
    r = c.post("/api/v1/auth/me/password",
               json={"current_password": PASSWORD, "new_password": STRONG})
    assert r.status_code == 200
    assert c.get("/api/v1/auth/me").status_code == 200  # the new cookie works
    client.cookies.clear()
    client.cookies.set(get_settings().auth_cookie_name, old)
    assert client.get("/api/v1/auth/me").status_code == 401
    client.cookies.clear()
    assert client.post("/api/v1/auth/login",
                       json={"email": me.email, "password": STRONG}).status_code == 200


def test_account_email_scrubbed_and_not_retried(make_tenant, login, log_email):
    t = make_tenant()
    admin = login(t.users["org_admin"])
    body = _invite(admin, t)
    with system_session() as db:
        msg = db.scalar(select(EmailMessage).where(
            EmailMessage.user_id == uuid.UUID(body["user"]["id"])))
        assert _token(body["link"]) in msg.body_text
        msg_id = msg.id
    email_svc.deliver_due(limit=500)
    with system_session() as db:
        msg = db.get(EmailMessage, msg_id)
        assert msg.status.value == "logged"
        assert _token(body["link"]) not in msg.body_text
    with system_session() as db:
        db.get(EmailMessage, msg_id).status = email_svc.EmailStatus.FAILED
        db.commit()
    get_settings().email_backend = "log"
    r = admin.post(f"/api/v1/email/messages/{msg_id}/retry")
    assert r.status_code == 422


def test_unconfigured_email_keeps_no_link(make_tenant, login):
    s = get_settings()
    before = (s.email_backend, s.smtp_host)
    s.email_backend, s.smtp_host = "smtp", None
    try:
        t = make_tenant()
        admin = login(t.users["org_admin"])
        body = _invite(admin, t)
        assert body["email_status"] == "skipped" and body["link"]
        with system_session() as db:
            msg = db.scalar(select(EmailMessage).where(
                EmailMessage.user_id == uuid.UUID(body["user"]["id"])))
            assert _token(body["link"]) not in msg.body_text
    finally:
        s.email_backend, s.smtp_host = before


def test_last_admin_guard_counts_usable_admins(make_tenant):
    from app.services.users import managers_left

    t = make_tenant()
    with system_session() as db:
        assert managers_left(db, t.org.id) == 1
        db.get(User, t.users["org_admin"].id).is_active = False
        db.flush()
        assert managers_left(db, t.org.id) == 0
        db.rollback()
