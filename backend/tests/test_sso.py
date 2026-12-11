"""OpenID Connect single sign-on against a fake identity provider.

The provider runs in-process behind ``httpx.MockTransport``: it publishes a discovery
document and RSA keys, checks PKCE at its token endpoint and signs ID tokens with
whatever claims a test asks for.
"""

import base64
import hashlib
import time
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import SecretStr
from sqlalchemy import select

from app.core.config import get_settings
from app.database.session import system_session
from app.models import AuditEvent, Role, SsoConfig, User
from app.services import sso
from tests.conftest import PASSWORD

ISSUER = "https://idp.example-sso.test"
CLIENT_ID = "rayhr-client"


class FakeIdP:
    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "key-1"
        self.pending: dict[str, dict] = {}  # code -> {claims, challenge}
        self.token_requests: list[dict] = []
        self.issuer = ISSUER

    def jwk(self) -> dict:
        data = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        return {**data, "kid": self.kid, "use": "sig", "alg": "RS256"}

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/.well-known/openid-configuration":
            return httpx.Response(200, json={
                "issuer": self.issuer, "authorization_endpoint": f"{ISSUER}/authorize",
                "token_endpoint": f"{ISSUER}/token", "jwks_uri": f"{ISSUER}/jwks",
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["client_secret_basic"]})
        if path == "/jwks":
            return httpx.Response(200, json={"keys": [self.jwk()]})
        if path == "/token":
            form = parse_qs(request.content.decode())
            self.token_requests.append({"form": form,
                                        "auth": request.headers.get("authorization")})
            grant = self.pending.pop(form["code"][0], None)
            if grant is None:
                return httpx.Response(400, json={"error": "invalid_grant"})
            verifier = form["code_verifier"][0]
            challenge = base64.urlsafe_b64encode(
                hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            if challenge != grant["challenge"]:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": "x", "token_type": "Bearer",
                                             "id_token": self.sign(grant["claims"])})
        return httpx.Response(404)

    def sign(self, claims: dict, key=None, kid=None) -> str:
        return jwt.encode(claims, key or self.key, algorithm="RS256",
                          headers={"kid": kid or self.kid})

    def authorise(self, authorize_url: str, **overrides) -> tuple[str, str]:
        """Plays the person signing in at the provider; returns (code, state)."""
        q = {k: v[0] for k, v in parse_qs(urlsplit(authorize_url).query).items()}
        assert q["client_id"] == CLIENT_ID and q["code_challenge_method"] == "S256"
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": CLIENT_ID, "sub": "sub-1", "iat": now,
                  "exp": now + 300, "nonce": q["nonce"], "email_verified": True,
                  "name": "Ada Lovelace"}
        claims.update(overrides)
        claims = {k: v for k, v in claims.items() if v is not None}
        code = uuid.uuid4().hex
        self.pending[code] = {"claims": claims, "challenge": q["code_challenge"]}
        return code, q["state"]


@pytest.fixture
def idp():
    s = get_settings()
    before = s.secrets_key
    s.secrets_key = SecretStr(Fernet.generate_key().decode())
    fake = FakeIdP()
    sso.transport = httpx.MockTransport(fake.handler)
    sso.clear_cache()
    yield fake
    sso.transport = None
    sso.clear_cache()
    s.secrets_key = before


def _own_domain(t) -> str:
    """Gives the tenant's accounts an email domain of their own (domains are unique)."""
    domain = f"{t.org.slug}.test"
    with system_session() as db:
        for key, u in t.users.items():
            db.get(User, u.id).email = u.email = f"{key}@{domain}"
        db.commit()
    return domain


def _role_id(t, key):
    with system_session() as db:
        return str(db.scalar(select(Role.id).where(Role.organisation_id == t.org.id,
                                                   Role.key == key)))


def _configure(c, domain, **extra):
    body = {"issuer": ISSUER, "client_id": CLIENT_ID, "client_secret": "s3cret-value",
            "allowed_domains": [domain], "enabled": True, **extra}
    r = c.put("/api/v1/sso", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _sign_in(client, idp, who, *, next_path=None, **claims):
    """``who`` is typed on the login page; ``claims`` override what the provider says."""
    client.cookies.clear()
    r = client.post("/api/v1/auth/sso/discover", json={"email": who, "next": next_path})
    assert r.status_code == 200, r.text
    r = client.get(r.json()["start_url"], follow_redirects=False)
    assert r.status_code == 303, r.text
    assert r.headers["location"].startswith(f"{ISSUER}/authorize?")
    claims.setdefault("email", who.lower())
    code, state = idp.authorise(r.headers["location"], **claims)
    return client.get(f"/api/v1/auth/sso/callback?code={code}&state={state}",
                      follow_redirects=False)


def _error(r) -> str:
    assert r.status_code == 303, r.text
    loc = r.headers["location"]
    assert loc.startswith("/login?sso_error="), loc
    return loc.split("=", 1)[1]


@pytest.fixture
def sso_tenant(make_tenant, login, client, idp):
    t = make_tenant()
    domain = _own_domain(t)
    c = login(t.users["org_admin"])
    _configure(c, domain)
    client.cookies.clear()
    return t, domain


def test_sign_in_binds_subject_and_audits(sso_tenant, client, idp):
    t, domain = sso_tenant
    r = _sign_in(client, idp, f"EMPLOYEE@{domain}", next_path="/leave", sub="person-42")
    assert r.status_code == 303 and r.headers["location"] == "/leave"
    assert get_settings().auth_cookie_name in r.cookies
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200 and me.json()["email"] == f"employee@{domain}"
    # client_secret_basic, and the stored secret was decrypted for the exchange
    sent = idp.token_requests[-1]
    assert sent["auth"].startswith("Basic ")
    assert "client_secret" not in sent["form"]
    with system_session() as db:
        user = db.get(User, t.users["employee"].id)
        assert user.sso_subject == "person-42" and user.last_login_at is not None
        event = db.scalar(select(AuditEvent).where(AuditEvent.entity_id == user.id,
                                                   AuditEvent.action == "auth.login")
                          .order_by(AuditEvent.occurred_at.desc()))
        assert event.details["method"] == "sso"
        cfg = db.scalar(select(SsoConfig).where(SsoConfig.organisation_id == t.org.id))
        assert cfg.last_success_at is not None

    # Signing in again by subject works even after the email changed at the provider.
    r = _sign_in(client, idp, f"employee@{domain}", sub="person-42",
                 email=f"renamed@{domain}")
    assert r.status_code == 303 and r.headers["location"] == "/command-centre"


def test_unsafe_next_is_ignored(sso_tenant, client, idp):
    _, domain = sso_tenant
    r = _sign_in(client, idp, f"employee@{domain}", next_path="//evil.example/x")
    assert r.headers["location"] == "/command-centre"


def test_state_must_match_cookie(sso_tenant, client, idp):
    _, domain = sso_tenant
    r = client.post("/api/v1/auth/sso/discover", json={"email": f"employee@{domain}"})
    r = client.get(r.json()["start_url"], follow_redirects=False)
    code, _state = idp.authorise(r.headers["location"], email=f"employee@{domain}")
    assert _error(client.get(f"/api/v1/auth/sso/callback?code={code}&state=forged",
                             follow_redirects=False)) == "state"
    client.cookies.clear()  # no cookie at all (login CSRF from another browser)
    assert _error(client.get(f"/api/v1/auth/sso/callback?code={code}&state={_state}",
                             follow_redirects=False)) == "state"


@pytest.mark.parametrize("claims,code", [
    ({"nonce": "replayed"}, "token"),
    ({"aud": "another-client"}, "token"),
    ({"iss": "https://other-idp.test"}, "token"),
    ({"exp": int(time.time()) - 3600}, "token"),
    ({"email_verified": False}, "unverified"),
])
def test_bad_id_tokens_are_refused(sso_tenant, client, idp, claims, code):
    t, domain = sso_tenant
    assert _error(_sign_in(client, idp, f"employee@{domain}", **claims)) == code
    assert client.get("/api/v1/auth/me").status_code == 401
    with system_session() as db:
        cfg = db.scalar(select(SsoConfig).where(SsoConfig.organisation_id == t.org.id))
        assert cfg.last_error and cfg.last_error_at


def test_token_signed_by_another_key_is_refused(sso_tenant, client, idp):
    _, domain = sso_tenant
    r = client.post("/api/v1/auth/sso/discover", json={"email": f"employee@{domain}"})
    r = client.get(r.json()["start_url"], follow_redirects=False)
    code, state = idp.authorise(r.headers["location"], email=f"employee@{domain}")
    real_sign = idp.sign
    attacker = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    idp.sign = lambda claims: real_sign(claims, key=attacker)
    assert _error(client.get(f"/api/v1/auth/sso/callback?code={code}&state={state}",
                             follow_redirects=False)) == "token"


def test_unsigned_token_is_refused(sso_tenant, client, idp):
    _, domain = sso_tenant
    r = client.post("/api/v1/auth/sso/discover", json={"email": f"employee@{domain}"})
    r = client.get(r.json()["start_url"], follow_redirects=False)
    code, state = idp.authorise(r.headers["location"], email=f"employee@{domain}")
    idp.sign = lambda claims: jwt.encode(claims, "shared", algorithm="HS256",
                                         headers={"kid": idp.kid})
    assert _error(client.get(f"/api/v1/auth/sso/callback?code={code}&state={state}",
                             follow_redirects=False)) == "token"


def test_domain_account_and_deactivation_rules(sso_tenant, client, idp):
    t, domain = sso_tenant
    # The provider vouches for an address outside the allowed domains.
    assert _error(_sign_in(client, idp, f"employee@{domain}",
                           email="someone@elsewhere.test")) == "domain"
    # No account and no provisioning role: an administrator must invite them.
    assert _error(_sign_in(client, idp, f"stranger@{domain}", sub="new")) == "no_account"
    with system_session() as db:
        assert db.scalar(select(User).where(User.email == f"stranger@{domain}")) is None
        db.get(User, t.users["line_manager"].id).is_active = False
        db.commit()
    assert _error(_sign_in(client, idp, f"line_manager@{domain}", sub="lm")) == "deactivated"


def test_reassigned_email_cannot_take_over_account(sso_tenant, client, idp):
    _, domain = sso_tenant
    assert _sign_in(client, idp, f"employee@{domain}", sub="original").status_code == 303
    # The provider later gives the same address to a different identity.
    assert _error(_sign_in(client, idp, f"employee@{domain}",
                           sub="newcomer")) == "linked_elsewhere"


def test_provisioning_with_a_safe_role(make_tenant, login, client, idp):
    t = make_tenant()
    domain = _own_domain(t)
    c = login(t.users["org_admin"])
    r = c.put("/api/v1/sso", json={"issuer": ISSUER, "client_id": CLIENT_ID,
                                   "allowed_domains": [domain], "enabled": True,
                                   "provision_role_id": _role_id(t, "org_admin")})
    assert r.status_code == 422 and "users.manage" in r.text
    overview = _configure(c, domain, provision_role_id=_role_id(t, "employee"))
    keys = {o["name"] for o in overview["provisioning_roles"]}
    assert "Organisation Administrator" not in keys and "HR Manager" in keys

    r = _sign_in(client, idp, f"grace@{domain}", sub="g-1", name="Grace Hopper")
    assert r.status_code == 303, r.headers.get("location")
    with system_session() as db:
        user = db.scalar(select(User).where(User.email == f"grace@{domain}"))
        assert user.full_name == "Grace Hopper" and user.password_hash is None
        assert [r.key for r in user.roles] == ["employee"] and user.sso_subject == "g-1"
        assert db.scalar(select(AuditEvent).where(AuditEvent.entity_id == user.id,
                                                  AuditEvent.action == "user.provisioned_sso"))


def test_discover_and_start_when_not_set_up(client, idp):
    r = client.post("/api/v1/auth/sso/discover", json={"email": "a@nowhere-at-all.test"})
    assert r.status_code == 404 and r.json()["code"] == "sso_not_set_up"
    r = client.get("/api/v1/auth/sso/start?org=no-such-org", follow_redirects=False)
    assert _error(r) == "not_set_up"
    r = client.get("/api/v1/auth/sso/callback?error=access_denied&state=x",
                   follow_redirects=False)
    assert _error(r) == "state"


def test_admin_api_hides_secret_and_encrypts_it(make_tenant, login, client, idp):
    t = make_tenant()
    domain = _own_domain(t)
    c = login(t.users["org_admin"])
    blank = c.get("/api/v1/sso").json()
    assert blank["config"] is None and blank["secrets_key_configured"] is True
    assert blank["redirect_uri"].endswith("/api/v1/auth/sso/callback")

    overview = _configure(c, domain)
    assert "s3cret-value" not in str(overview)
    assert overview["config"]["has_client_secret"] is True
    with system_session() as db:
        cfg = db.scalar(select(SsoConfig).where(SsoConfig.organisation_id == t.org.id))
        assert "s3cret" not in cfg.client_secret_encrypted
        event = db.scalar(select(AuditEvent).where(AuditEvent.action == "sso.configured",
                                                   AuditEvent.organisation_id == t.org.id))
        assert "s3cret" not in str(event.details) and event.details["secret_changed"]

    # Omitting the secret keeps it; "" removes it.
    body = {"issuer": ISSUER, "client_id": CLIENT_ID, "allowed_domains": [domain],
            "enabled": True}
    assert c.put("/api/v1/sso", json=body).json()["config"]["has_client_secret"] is True
    assert c.put("/api/v1/sso", json={**body, "client_secret": ""}
                 ).json()["config"]["has_client_secret"] is False

    check = c.post("/api/v1/sso/check").json()
    assert check["ok"] is True and "1 signing key" in check["message"]

    # Only organisation managers see or change it.
    c = login(t.users["hr_manager"])
    assert c.get("/api/v1/sso").status_code == 403
    assert c.delete("/api/v1/sso").status_code == 403
    c = login(t.users["org_admin"])
    assert c.delete("/api/v1/sso").status_code == 204
    assert c.get("/api/v1/sso").json()["config"] is None


def test_secret_needs_a_secrets_key(make_tenant, login, idp):
    t = make_tenant()
    domain = _own_domain(t)
    c = login(t.users["org_admin"])
    get_settings().secrets_key = None
    r = c.put("/api/v1/sso", json={"issuer": ISSUER, "client_id": CLIENT_ID,
                                   "client_secret": "abc", "allowed_domains": [domain]})
    assert r.status_code == 422 and r.json()["code"] == "secrets_key_missing"


def test_configuration_validation(make_tenant, login, idp):
    a, b = make_tenant(), make_tenant()
    domain_a = _own_domain(a)
    _own_domain(b)
    _configure(login(a.users["org_admin"]), domain_a)
    c = login(b.users["org_admin"])
    base = {"issuer": ISSUER, "client_id": CLIENT_ID, "enabled": False}
    # A domain can belong to one organisation only.
    assert c.put("/api/v1/sso", json={**base, "allowed_domains": [domain_a]}
                 ).status_code == 409
    for issuer in ("http://idp.example.test", "ftp://x.test", "https://user:pw@idp.test"):
        r = c.put("/api/v1/sso", json={**base, "issuer": issuer,
                                       "allowed_domains": ["b.example.test"]})
        assert r.status_code == 422, issuer
    assert c.put("/api/v1/sso", json={**base, "allowed_domains": ["not a domain"]}
                 ).status_code == 422
    r = c.put("/api/v1/sso", json={**base, "allowed_domains": ["b.example.test"],
                                   "required": True})
    assert r.status_code == 422  # required needs enabled


def test_check_url_guards():
    sso.check_url("https://idp.example.com/x")
    sso.check_url("http://localhost:9000/x")  # local development only
    for bad in ("http://idp.example.com", "file:///etc/passwd", "https://u:p@idp.test",
                "gopher://idp.test"):
        with pytest.raises(sso.SsoFailure):
            sso.check_url(bad)
    s = get_settings()
    before = s.environment
    s.environment = "production"
    try:
        for bad in ("http://localhost:9000/x", "https://127.0.0.1/x", "https://10.0.0.5/x",
                    "https://169.254.169.254/latest"):
            with pytest.raises(sso.SsoFailure):
                sso.check_url(bad)
    finally:
        s.environment = before


def test_required_sso_blocks_passwords_except_for_admins(sso_tenant, login, client, idp):
    t, domain = sso_tenant
    c = login(t.users["org_admin"])
    _configure(c, domain, required=True)
    client.cookies.clear()
    r = client.post("/api/v1/auth/login", json={"email": t.users["employee"].email,
                                                "password": PASSWORD})
    assert r.status_code == 403 and r.json()["code"] == "sso_required"
    # Accounts that manage users keep their password as the way back in.
    login(t.users["org_admin"])
    # SSO still works for everyone.
    assert _sign_in(client, idp, f"employee@{domain}").status_code == 303

    # Invitations send a sign-in address instead of a password link; resets are refused.
    c = login(t.users["org_admin"])
    get_settings().email_backend, before = "log", get_settings().email_backend
    try:
        r = c.post("/api/v1/users", json={"email": f"new@{domain}", "full_name": "New Person",
                                          "role_ids": [_role_id(t, "employee")]})
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["purpose"] == "sso" and body["expires_at"] is None
        assert body["link"].endswith("/login?sso=1")
        assert body["user"]["pending_link"] is None
        r = c.post(f"/api/v1/users/{t.users['employee'].id}/password-link")
        assert r.status_code == 422 and r.json()["code"] == "sso_required"
    finally:
        get_settings().email_backend = before


def test_requiring_sso_keeps_a_way_back_in(make_tenant, login, idp):
    t = make_tenant()
    domain = _own_domain(t)
    c = login(t.users["org_admin"])
    with system_session() as db:  # the only account that manages users has no password
        db.get(User, t.users["org_admin"].id).password_hash = None
        db.commit()
    r = c.put("/api/v1/sso", json={"issuer": ISSUER, "client_id": CLIENT_ID,
                                   "allowed_domains": [domain], "enabled": True,
                                   "required": True})
    assert r.status_code == 422 and "password" in r.text


def test_changing_provider_unlinks_accounts(sso_tenant, login, client, idp):
    t, domain = sso_tenant
    assert _sign_in(client, idp, f"employee@{domain}", sub="old-sub").status_code == 303
    c = login(t.users["org_admin"])
    new_issuer = "https://idp2.example-sso.test"
    idp.issuer = new_issuer  # the fake answers for any host
    r = c.put("/api/v1/sso", json={"issuer": new_issuer, "client_id": CLIENT_ID,
                                   "allowed_domains": [domain], "enabled": False})
    assert r.status_code == 200, r.text
    with system_session() as db:
        assert db.get(User, t.users["employee"].id).sso_subject is None
