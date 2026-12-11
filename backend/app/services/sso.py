"""OpenID Connect single sign-on, one identity provider per organisation.

Flow (authorization code with PKCE):

1. ``start``: RayHR reads the provider's discovery document, makes a random ``state``,
   ``nonce`` and PKCE verifier, keeps them in a short-lived signed cookie, and sends the
   browser to the provider.
2. ``callback``: the state must match the cookie (no login CSRF). RayHR swaps the code
   for tokens over a back channel and checks the ID token: signature against the
   provider's published keys (asymmetric algorithms only), issuer, audience, expiry,
   nonce, and that the email is verified and in an allowed domain.
3. The person must already have an active account in that organisation, unless the
   organisation chose a role for automatic accounts. The provider's subject is bound to
   the account at the first sign-in, so a reassigned email at the provider can't take
   over someone else's account.

URLs from configuration are fetched only over HTTPS (plain HTTP is allowed for localhost
outside production), redirects aren't followed, and in production addresses that
resolve to private networks are refused, so the configuration can't be used to reach
internal services.
"""

import base64
import hashlib
import hmac
import ipaddress
import logging
import re
import secrets
import socket
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode, urlsplit

import httpx
import jwt
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import secrets as secret_box
from app.core.config import get_settings
from app.core.errors import BusinessRuleError, ConflictError, NotFoundError
from app.core.security import create_access_token
from app.models import Organisation, Role, SsoConfig, User
from app.models.enums import ActorType
from app.services import audit
from app.services.audit import Actor

log = logging.getLogger("rayhr.sso")

STATE_COOKIE = "rayhr_sso_state"
STATE_TTL = timedelta(minutes=10)
CACHE_SECONDS = 600
MAX_BYTES = 512 * 1024
ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"]
# A role given to automatic accounts must not carry administrative power.
NOT_FOR_PROVISIONING = {"users.manage", "organisation.manage", "agents.manage"}
_DOMAIN = re.compile(r"^(?=.{3,253}$)([a-z0-9-]{1,63}\.)+[a-z]{2,63}$")

# Tests swap this for an httpx.MockTransport.
transport: httpx.BaseTransport | None = None


class SsoFailure(Exception):
    """A sign-in that can't go ahead. ``code`` is shown to the person as a message."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def now_utc() -> datetime:
    return datetime.now(UTC)


def redirect_uri() -> str:
    s = get_settings()
    return f"{s.app_url.rstrip('/')}{s.api_v1_prefix}/auth/sso/callback"


# --- Fetching from the provider ------------------------------------------------------------

def check_url(url: str) -> None:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    local = host in ("localhost", "127.0.0.1", "::1")
    production = get_settings().is_production
    if parts.scheme != "https" and not (parts.scheme == "http" and local and not production):
        raise SsoFailure("config", f"{url} must use https://")
    if not host or parts.username or parts.password:
        raise SsoFailure("config", f"{url} isn't a valid address")
    if production:
        try:
            infos = socket.getaddrinfo(host, parts.port or 443, proto=socket.IPPROTO_TCP)
        except OSError:
            raise SsoFailure("config", f"{host} can't be resolved") from None
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if not ip.is_global:
                raise SsoFailure("config", f"{host} resolves to a private address")


def _client() -> httpx.Client:
    return httpx.Client(timeout=5.0, follow_redirects=False, transport=transport,
                        headers={"User-Agent": "RayHR-SSO"})


def _json(response: httpx.Response, what: str) -> dict:
    if len(response.content) > MAX_BYTES:
        raise SsoFailure("provider", f"The provider's {what} is too large")
    if response.status_code != 200:
        raise SsoFailure("provider", f"The provider answered {response.status_code} for {what}")
    try:
        data = response.json()
    except ValueError:
        raise SsoFailure("provider", f"The provider's {what} isn't JSON") from None
    if not isinstance(data, dict):
        raise SsoFailure("provider", f"The provider's {what} isn't a JSON object")
    return data


_cache: dict[str, tuple[float, dict]] = {}
_cache_lock = threading.Lock()


def _cached(key: str) -> dict | None:
    with _cache_lock:
        hit = _cache.get(key)
        return hit[1] if hit and time.monotonic() - hit[0] < CACHE_SECONDS else None


def _store(key: str, value: dict) -> None:
    with _cache_lock:
        _cache[key] = (time.monotonic(), value)


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _norm(issuer: str) -> str:
    return issuer.rstrip("/")


def discover(issuer: str, *, fresh: bool = False) -> dict:
    key = f"discovery:{issuer}"
    if not fresh and (hit := _cached(key)):
        return hit
    url = f"{_norm(issuer)}/.well-known/openid-configuration"
    check_url(url)
    try:
        with _client() as c:
            doc = _json(c.get(url), "discovery document")
    except httpx.HTTPError as e:
        raise SsoFailure("provider", f"The provider couldn't be reached ({e.__class__.__name__})"
                         ) from None
    if _norm(str(doc.get("issuer", ""))) != _norm(issuer):
        raise SsoFailure("config", "The discovery document names a different issuer "
                                   f"({doc.get('issuer')!r})")
    for field in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not isinstance(doc.get(field), str):
            raise SsoFailure("provider", f"The discovery document has no {field}")
        check_url(doc[field])
    _store(key, doc)
    return doc


def _jwks(uri: str, *, fresh: bool = False) -> jwt.PyJWKSet:
    key = f"jwks:{uri}"
    data = None if fresh else _cached(key)
    if data is None:
        check_url(uri)
        try:
            with _client() as c:
                data = _json(c.get(uri), "signing keys")
        except httpx.HTTPError as e:
            raise SsoFailure("provider", f"The provider's keys couldn't be fetched "
                                         f"({e.__class__.__name__})") from None
        _store(key, data)
    try:
        return jwt.PyJWKSet.from_dict(data)
    except jwt.PyJWTError:
        raise SsoFailure("provider", "The provider's signing keys can't be read") from None


def _signing_key(doc: dict, token: str) -> jwt.PyJWK:
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        raise SsoFailure("token", "The ID token is malformed") from None
    if header.get("alg") not in ALGORITHMS:
        raise SsoFailure("token", f"The ID token uses an algorithm RayHR doesn't accept "
                                  f"({header.get('alg')!r})")
    kid = header.get("kid")
    for fresh in (False, True):  # a new key may have been published since we cached
        keys = _jwks(doc["jwks_uri"], fresh=fresh).keys
        match = [k for k in keys if kid is None or k.key_id == kid]
        if len(match) == 1 or (match and kid is not None):
            return match[0]
    raise SsoFailure("token", "The ID token was signed with an unknown key")


# --- Configuration -------------------------------------------------------------------------

def get_config(db: Session, org_id: uuid.UUID) -> SsoConfig | None:
    return db.scalar(select(SsoConfig).where(SsoConfig.organisation_id == org_id))


def _clean_domains(domains: list[str]) -> list[str]:
    out = []
    for d in domains:
        d = d.strip().lower().lstrip("@")
        if not d:
            continue
        if not _DOMAIN.match(d):
            raise BusinessRuleError(f"{d!r} isn't a valid email domain")
        if d not in out:
            out.append(d)
    return out


def _domains_taken(system_db: Session, org_id: uuid.UUID, domains: list[str]) -> list[str]:
    taken = set()
    for cfg in system_db.scalars(select(SsoConfig).where(SsoConfig.organisation_id != org_id)):
        taken |= set(cfg.allowed_domains or []) & set(domains)
    return sorted(taken)


def break_glass_accounts(db: Session, org_id: uuid.UUID) -> int:
    """Active accounts that can manage users and still have a password."""
    users = db.scalars(select(User).where(User.organisation_id == org_id,
                                          User.is_active.is_(True),
                                          User.password_hash.is_not(None)))
    return sum(1 for u in users if "users.manage" in u.permission_codes)


def save_config(db: Session, system_db: Session, actor: Actor, *, issuer: str, client_id: str,
                client_secret: str | None, allowed_domains: list[str], enabled: bool,
                required: bool, provision_role_id: uuid.UUID | None) -> SsoConfig:
    """``client_secret``: None keeps the stored one, "" removes it."""
    org_id = actor.organisation_id
    issuer = issuer.strip()
    client_id = client_id.strip()
    try:
        check_url(issuer)
    except SsoFailure as f:
        raise BusinessRuleError(f.detail) from None
    if not client_id:
        raise BusinessRuleError("Enter the client ID from your identity provider")
    domains = _clean_domains(allowed_domains)
    if not domains:
        raise BusinessRuleError("Add at least one email domain, such as example.com")
    clash = _domains_taken(system_db, org_id, domains)
    if clash:
        raise ConflictError(f"{', '.join(clash)} is already used for single sign-on by "
                            "another organisation in RayHR.")
    if required and not enabled:
        raise BusinessRuleError("Switch single sign-on on before making it required")
    if required and break_glass_accounts(db, org_id) < 1:
        raise BusinessRuleError(
            "Keep at least one active account that can manage users with a password before "
            "requiring single sign-on, so you can still get in if the provider fails.")
    role = None
    if provision_role_id:
        role = db.scalar(select(Role).where(Role.id == provision_role_id,
                                            Role.organisation_id == org_id))
        if not role:
            raise NotFoundError("Role not found")
        risky = sorted({p.code for p in role.permissions} & NOT_FOR_PROVISIONING)
        if risky:
            raise BusinessRuleError(
                f"{role.name} includes {', '.join(risky)}, which automatic accounts can't be "
                "given. Choose a role without administrative permissions.")

    cfg = get_config(db, org_id)
    created = cfg is None
    if created:
        cfg = SsoConfig(organisation_id=org_id, issuer=issuer, client_id=client_id,
                        allowed_domains=domains)
        db.add(cfg)
    before = None if created else {
        "issuer": cfg.issuer, "client_id": cfg.client_id, "domains": cfg.allowed_domains,
        "enabled": cfg.enabled, "required": cfg.required,
        "provision_role_id": str(cfg.provision_role_id) if cfg.provision_role_id else None}
    secret_changed = False
    if client_secret is not None:
        secret_changed = True
        cfg.client_secret_encrypted = secret_box.encrypt(client_secret) if client_secret else None
    if enabled:
        try:
            discover(issuer, fresh=True)
        except SsoFailure as f:
            raise BusinessRuleError(f"RayHR couldn't use this provider: {f.detail}",
                                    code="sso_provider") from None
    unlinked = 0
    if not created and _norm(cfg.issuer) != _norm(issuer):
        # Subjects are only unique per provider: links to the old one mean nothing now.
        for user in db.scalars(select(User).where(User.organisation_id == org_id,
                                                  User.sso_subject.is_not(None))):
            user.sso_subject = None
            unlinked += 1
    cfg.issuer, cfg.client_id, cfg.allowed_domains = issuer, client_id, domains
    cfg.enabled, cfg.required = enabled, required
    cfg.provision_role_id = role.id if role else None
    db.flush()
    after = {"issuer": issuer, "client_id": client_id, "domains": domains, "enabled": enabled,
             "required": required, "provision_role_id": str(role.id) if role else None}
    audit.record(db, actor, action="sso.configured" if created else "sso.updated",
                 category="security", entity_type="sso_config", entity_id=cfg.id,
                 summary=("Set up single sign-on" if created else "Changed single sign-on")
                 + f" ({'on' if enabled else 'off'}{', required' if required else ''})",
                 details={"before": before, "after": after, "secret_changed": secret_changed,
                          "accounts_unlinked": unlinked})
    db.commit()
    db.refresh(cfg)
    return cfg


def delete_config(db: Session, actor: Actor) -> None:
    cfg = get_config(db, actor.organisation_id)
    if not cfg:
        return
    audit.record(db, actor, action="sso.removed", category="security", entity_type="sso_config",
                 entity_id=cfg.id,
                 summary="Removed single sign-on; people sign in with passwords again",
                 details={"issuer": cfg.issuer})
    db.delete(cfg)
    db.commit()


def check_config(cfg: SsoConfig) -> dict:
    """Check discovery and keys without signing anyone in."""
    try:
        doc = discover(cfg.issuer, fresh=True)
        keys = _jwks(doc["jwks_uri"], fresh=True).keys
    except SsoFailure as f:
        return {"ok": False, "message": f.detail}
    if not keys:
        return {"ok": False, "message": "The provider publishes no signing keys"}
    supported = doc.get("code_challenge_methods_supported")
    note = "" if not supported or "S256" in supported else \
        " The provider doesn't list PKCE (S256) support; sign-in may fail."
    return {"ok": True, "message": f"Found the provider and {len(keys)} signing "
                                   f"key{'s' if len(keys) != 1 else ''}.{note}",
            "authorization_endpoint": doc["authorization_endpoint"]}


def sso_required_for(db: Session, user: User) -> bool:
    """Password sign-in is refused when the organisation requires SSO, except for
    accounts that can manage users (the way back in if the provider fails)."""
    cfg = get_config(db, user.organisation_id)
    return bool(cfg and cfg.enabled and cfg.required
                and "users.manage" not in user.permission_codes)


# --- Sign-in -------------------------------------------------------------------------------

def find_for_email(system_db: Session, email: str) -> Organisation | None:
    domain = email.strip().lower().rsplit("@", 1)[-1] if "@" in email else ""
    if not domain:
        return None
    for cfg in system_db.scalars(select(SsoConfig).where(SsoConfig.enabled.is_(True))):
        if domain in (cfg.allowed_domains or []):
            org = system_db.get(Organisation, cfg.organisation_id)
            return org if org and org.is_active else None
    return None


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def safe_next(path: str | None) -> str:
    return path if path and path.startswith("/") and not path.startswith("//") \
        and "\\" not in path else "/command-centre"


def start(system_db: Session, org_slug: str, *, next_path: str | None,
          login_hint: str | None) -> tuple[str, str]:
    """Returns (provider URL, signed state cookie)."""
    org = system_db.scalar(select(Organisation).where(Organisation.slug == org_slug))
    cfg = get_config(system_db, org.id) if org and org.is_active else None
    if not cfg or not cfg.enabled:
        raise SsoFailure("not_set_up", f"No enabled SSO for {org_slug!r}")
    doc = discover(cfg.issuer)
    state, nonce, verifier = (secrets.token_urlsafe(24), secrets.token_urlsafe(24),
                              secrets.token_urlsafe(48))
    settings = get_settings()
    cookie = jwt.encode({"typ": "sso_state", "org": str(org.id), "state": state,
                         "nonce": nonce, "verifier": verifier, "next": safe_next(next_path),
                         "exp": now_utc() + STATE_TTL},
                        settings.jwt_secret.get_secret_value(), algorithm=settings.jwt_algorithm)
    params = {"response_type": "code", "client_id": cfg.client_id,
              "redirect_uri": redirect_uri(), "scope": "openid email profile",
              "state": state, "nonce": nonce,
              "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
              "code_challenge_method": "S256"}
    if login_hint and len(login_hint) <= 320:
        params["login_hint"] = login_hint
    sep = "&" if "?" in doc["authorization_endpoint"] else "?"
    return f"{doc['authorization_endpoint']}{sep}{urlencode(params)}", cookie


@dataclass
class SignedIn:
    user: User
    token: str
    next_path: str
    provisioned: bool


def _fail(system_db: Session, cfg: SsoConfig | None, code: str, detail: str) -> SsoFailure:
    log.warning("SSO sign-in refused (%s): %s", code, detail)
    if cfg is not None:
        system_db.rollback()
        cfg = system_db.get(SsoConfig, cfg.id)
        if cfg:
            cfg.last_error, cfg.last_error_at = detail[:500], now_utc()
            system_db.commit()
    return SsoFailure(code, detail)


def _exchange(cfg: SsoConfig, doc: dict, code: str, verifier: str) -> dict:
    data = {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(),
            "code_verifier": verifier}
    auth = None
    secret = secret_box.decrypt(cfg.client_secret_encrypted) if cfg.client_secret_encrypted \
        else None
    methods = doc.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
    if secret and "client_secret_basic" in methods:
        auth = (cfg.client_id, secret)
    else:
        data["client_id"] = cfg.client_id
        if secret:
            data["client_secret"] = secret
    try:
        with _client() as c:
            r = c.post(doc["token_endpoint"], data=data, auth=auth,
                       headers={"Accept": "application/json"})
    except httpx.HTTPError as e:
        raise SsoFailure("provider", f"The token endpoint couldn't be reached "
                                     f"({e.__class__.__name__})") from None
    if r.status_code != 200:
        err = ""
        try:
            err = str(r.json().get("error", ""))[:60]
        except ValueError:
            pass
        raise SsoFailure("provider", f"The provider refused the code ({r.status_code} {err})"
                         .strip())
    return _json(r, "token response")


def _claims(cfg: SsoConfig, doc: dict, id_token: str, nonce: str) -> dict:
    key = _signing_key(doc, id_token)
    try:
        claims = jwt.decode(id_token, key=key, algorithms=ALGORITHMS, audience=cfg.client_id,
                            issuer=doc["issuer"], leeway=60,
                            options={"require": ["exp", "iat", "sub", "iss", "aud"]})
    except jwt.PyJWTError as e:
        raise SsoFailure("token", f"The ID token isn't valid ({e.__class__.__name__}: {e})"
                         ) from None
    aud = claims.get("aud")
    if isinstance(aud, list) and len(aud) > 1 and claims.get("azp") != cfg.client_id:
        raise SsoFailure("token", "The ID token was issued for another client")
    if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
        raise SsoFailure("token", "The ID token's nonce doesn't match this sign-in")
    return claims


def callback(system_db: Session, *, code: str | None, state: str | None, error: str | None,
             cookie: str | None, ip_address: str | None, request_id: str | None) -> SignedIn:
    settings = get_settings()
    try:
        saved = jwt.decode(cookie or "", settings.jwt_secret.get_secret_value(),
                           algorithms=[settings.jwt_algorithm],
                           options={"require": ["exp", "state", "org"]})
        if saved.get("typ") != "sso_state":
            raise jwt.InvalidTokenError("wrong type")
    except jwt.PyJWTError:
        raise _fail(system_db, None, "state", "Missing or expired SSO state cookie") from None
    if not state or not hmac.compare_digest(state, saved["state"]):
        raise _fail(system_db, None, "state", "SSO state doesn't match")
    org = system_db.get(Organisation, uuid.UUID(saved["org"]))
    cfg = get_config(system_db, org.id) if org else None
    if not org or not org.is_active or not cfg or not cfg.enabled:
        raise _fail(system_db, None, "not_set_up", "SSO was switched off during sign-in")
    if error:
        raise _fail(system_db, cfg, "provider",
                    "The provider didn't sign the person in: "
                    + re.sub(r"[^a-z_]", "", error.lower())[:40])
    if not code:
        raise _fail(system_db, cfg, "provider", "The provider sent no authorization code")
    try:
        doc = discover(cfg.issuer)
        tokens = _exchange(cfg, doc, code, saved["verifier"])
        if not isinstance(tokens.get("id_token"), str):
            raise SsoFailure("provider", "The provider sent no ID token")
        claims = _claims(cfg, doc, tokens["id_token"], saved["nonce"])
    except SsoFailure as f:
        raise _fail(system_db, cfg, f.code, f.detail) from None

    email = str(claims.get("email") or "").strip().lower()
    if not email or "@" not in email:
        raise _fail(system_db, cfg, "no_email", "The ID token has no email address; ask for "
                                                "the email scope")
    if claims.get("email_verified") is False:
        raise _fail(system_db, cfg, "unverified", f"The provider hasn't verified {email}")
    if email.rsplit("@", 1)[1] not in (cfg.allowed_domains or []):
        raise _fail(system_db, cfg, "domain", f"{email} isn't in an allowed domain")
    subject = str(claims["sub"])[:255]

    user = system_db.scalar(select(User).where(User.organisation_id == org.id,
                                               User.sso_subject == subject))
    if user is None:
        user = system_db.scalar(select(User).where(User.email == email))
        if user is not None and user.organisation_id != org.id:
            raise _fail(system_db, cfg, "no_account",
                        f"{email} belongs to an account in another organisation")
        if user is not None and user.sso_subject and user.sso_subject != subject:
            raise _fail(system_db, cfg, "linked_elsewhere",
                        f"{email} is linked to a different identity at the provider")
    provisioned = False
    if user is None:
        role = system_db.get(Role, cfg.provision_role_id) if cfg.provision_role_id else None
        if role is None or role.organisation_id != org.id:
            raise _fail(system_db, cfg, "no_account",
                        f"{email} has no RayHR account; an administrator must invite them")
        name = str(claims.get("name") or "").strip() or " ".join(
            str(claims.get(k) or "").strip() for k in ("given_name", "family_name")).strip() \
            or email.split("@")[0]
        user = User(organisation_id=org.id, email=email, full_name=name[:200],
                    password_hash=None, is_active=True, roles=[role])
        system_db.add(user)
        try:
            system_db.flush()
        except IntegrityError:
            raise _fail(system_db, cfg, "no_account", f"{email} couldn't be given an account"
                        ) from None
        provisioned = True
    if not user.is_active:
        raise _fail(system_db, cfg, "deactivated", f"{email}'s account is deactivated")

    now = now_utc()
    user.sso_subject = subject
    user.last_login_at = now
    cfg.last_success_at = now
    actor = Actor(ActorType.USER, user.id, user.full_name, org.id, ip_address, request_id)
    if provisioned:
        audit.record(system_db, actor, action="user.provisioned_sso", category="security",
                     entity_type="user", entity_id=user.id,
                     summary=f"Account created for {user.full_name} ({email}) at their first "
                             f"single sign-on", details={"roles": [r.key for r in user.roles]})
    audit.record(system_db, actor, action="auth.login", category="security",
                 entity_type="user", entity_id=user.id,
                 summary=f"{user.full_name} signed in with single sign-on",
                 details={"method": "sso"})
    system_db.commit()
    token = create_access_token(user_id=user.id, org_id=org.id, token_version=user.token_version)
    return SignedIn(user=user, token=token, next_path=saved.get("next") or "/command-centre",
                    provisioned=provisioned)
