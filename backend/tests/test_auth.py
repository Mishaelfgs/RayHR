from sqlalchemy import select

from app.core.security import create_access_token
from app.database.session import system_session
from app.models import AuditEvent, User
from tests.conftest import PASSWORD


def test_login_sets_httponly_cookie_and_me(client, make_tenant):
    t = make_tenant()
    user = t.users["hr_officer"]
    r = client.post("/api/v1/auth/login", json={"email": user.email.upper(), "password": PASSWORD})
    assert r.status_code == 200
    body = r.json()
    assert body["email"] == user.email
    assert "employees.write" in body["permissions"]
    assert "access_token" not in body  # the token is never exposed to JavaScript
    cookie = r.headers["set-cookie"]
    assert "httponly" in cookie.lower() and "samesite=lax" in cookie.lower()
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200 and me.json()["organisation"]["id"] == str(t.org.id)


def test_wrong_password_is_rejected_and_audited(client, make_tenant):
    t = make_tenant()
    user = t.users["employee"]
    r = client.post("/api/v1/auth/login", json={"email": user.email, "password": "nope"})
    assert r.status_code == 401
    r = client.post("/api/v1/auth/login", json={"email": "ghost@example.com", "password": "x"})
    assert r.status_code == 401
    with system_session() as db:
        actions = list(db.scalars(select(AuditEvent.action)
                                  .where(AuditEvent.organisation_id == t.org.id)))
    assert "auth.login_failed" in actions


def test_login_requires_csrf_header(client, make_tenant):
    t = make_tenant()
    del client.headers["X-Requested-With"]
    r = client.post("/api/v1/auth/login",
                    json={"email": t.users["employee"].email, "password": PASSWORD})
    assert r.status_code == 403


def test_cookie_state_change_requires_csrf_header(login, make_tenant):
    t = make_tenant()
    c = login(t.users["employee"])
    del c.headers["X-Requested-With"]
    assert c.post("/api/v1/notifications/read-all").status_code == 403
    assert c.get("/api/v1/auth/me").status_code == 200  # safe methods unaffected


def test_login_rate_limited(client, make_tenant):
    t = make_tenant()
    email = t.users["employee"].email
    codes = [client.post("/api/v1/auth/login", json={"email": email, "password": "bad"}).status_code
             for _ in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429


def test_unauthenticated_and_garbage_tokens(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    r = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not.a.token"})
    assert r.status_code == 401


def test_bearer_token_supported(client, make_tenant):
    t = make_tenant()
    u = t.users["employee"]
    token = create_access_token(user_id=u.id, org_id=t.org.id, token_version=0)
    r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_token_with_wrong_org_claim_rejected(client, make_tenant):
    a, b = make_tenant(), make_tenant()
    u = a.users["org_admin"]
    token = create_access_token(user_id=u.id, org_id=b.org.id, token_version=0)
    r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_logout_all_revokes_existing_tokens(login, make_tenant):
    t = make_tenant()
    u = t.users["employee"]
    old = create_access_token(user_id=u.id, org_id=t.org.id, token_version=0)
    c = login(u)
    assert c.post("/api/v1/auth/logout-all").status_code == 204
    r = c.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old}"})
    assert r.status_code == 401


def test_deactivated_user_cannot_sign_in_or_use_session(login, client, make_tenant):
    t = make_tenant()
    u = t.users["employee"]
    c = login(u)
    with system_session() as db:
        db.get(User, u.id).is_active = False
        db.commit()
    assert c.get("/api/v1/auth/me").status_code == 401
    c.cookies.clear()
    r = c.post("/api/v1/auth/login", json={"email": u.email, "password": PASSWORD})
    assert r.status_code == 401
