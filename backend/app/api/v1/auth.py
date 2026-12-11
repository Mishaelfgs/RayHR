import logging
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.api.deps import CSRF_HEADER, Principal, get_principal
from app.core import metrics
from app.core.config import get_settings
from app.core.errors import NotFoundError, PermissionDeniedError
from app.core.rate_limit import SlidingWindowLimiter
from app.database.session import system_session
from app.models import Organisation, User
from app.models.enums import ActorType
from app.schemas.auth import (
    CurrentUser,
    LoginRequest,
    OrganisationSummary,
    PreferencesInput,
    RoleSummary,
)
from app.schemas.sso import SsoDiscoverInput, SsoDiscoverRead
from app.schemas.users import (
    ChangePasswordInput,
    PasswordTokenInput,
    PasswordTokenRead,
    SetPasswordInput,
)
from app.services import accounts, audit, sso
from app.services.audit import Actor
from app.services.auth import InvalidCredentials, SsoRequired, authenticate, normalise_email

router = APIRouter(prefix="/auth", tags=["auth"])
log = logging.getLogger("rayhr.auth")

_settings = get_settings()
login_limiter = SlidingWindowLimiter(_settings.login_rate_limit_attempts,
                                     _settings.login_rate_limit_window_seconds, name="login")
# Every attempt on one account from anywhere: guessing spread across many addresses.
account_limiter = SlidingWindowLimiter(_settings.login_account_attempts,
                                       _settings.login_account_window_seconds,
                                       name="login_account")
# Password links and password changes: per client address, generous enough for typos.
password_limiter = SlidingWindowLimiter(10, 60, name="password")


def _too_many(decision, detail: str) -> HTTPException:
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail=detail,
                         headers={"Retry-After": str(decision.retry_after)})


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _require_csrf(request: Request) -> None:
    if not request.headers.get(CSRF_HEADER):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Missing CSRF header")


def _limit(key: str) -> None:
    decision = password_limiter.hit(key)
    if not decision:
        raise _too_many(decision, "Too many attempts. Please wait a minute.")


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        _settings.auth_cookie_name, token, httponly=True, secure=_settings.auth_cookie_secure,
        samesite="lax", max_age=_settings.access_token_ttl_minutes * 60, path="/",
    )


def _current_user(principal: Principal, db: Session) -> CurrentUser:
    user = principal.user
    org = db.get(Organisation, principal.organisation_id)
    return CurrentUser(
        id=user.id, email=user.email, full_name=user.full_name, employee_id=user.employee_id,
        organisation=OrganisationSummary.model_validate(org),
        roles=[RoleSummary.model_validate(r) for r in user.roles],
        permissions=sorted(principal.permissions),
        email_notifications=user.email_notifications,
    )


@router.post("/login", response_model=CurrentUser)
def login(payload: LoginRequest, request: Request, response: Response) -> CurrentUser:
    if not request.headers.get(CSRF_HEADER):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Missing CSRF header")
    ip = request.client.host if request.client else "unknown"
    email = normalise_email(payload.email)
    key = f"{ip}:{email}"
    decision = login_limiter.hit(key)
    if not decision:
        metrics.SIGN_INS.labels("password", "rate_limited").inc()
        raise _too_many(decision, "Too many sign-in attempts. Please wait a minute.")
    decision = account_limiter.hit(email)
    if not decision:
        metrics.SIGN_INS.labels("password", "rate_limited").inc()
        log.warning("sign-in attempts paused for an account after repeated tries",
                    extra={"request_id": getattr(request.state, "request_id", None)})
        raise _too_many(decision, "Too many sign-in attempts for this account. Please wait "
                                  "a few minutes and try again.")
    with system_session() as db:
        try:
            user, token = authenticate(db, email=payload.email, password=payload.password,
                                       ip_address=ip,
                                       request_id=getattr(request.state, "request_id", None))
        except InvalidCredentials:
            metrics.SIGN_INS.labels("password", "invalid").inc()
            raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                                detail="Invalid email or password") from None
        except SsoRequired:
            metrics.SIGN_INS.labels("password", "sso_required").inc()
            login_limiter.reset(key)
            account_limiter.reset(email)
            raise PermissionDeniedError(
                "Your organisation signs in with single sign-on. Use “Sign in with single "
                "sign-on” instead.", code="sso_required") from None
        login_limiter.reset(key)
        account_limiter.reset(email)
        metrics.SIGN_INS.labels("password", "success").inc()
        _set_session_cookie(response, token)
        principal = Principal(user=user, organisation_id=user.organisation_id,
                      permissions=frozenset(user.permission_codes),
                      actor=Actor(ActorType.USER, user.id, user.full_name, user.organisation_id))
        return _current_user(principal, db)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response,
           principal: Principal = Depends(get_principal)) -> Response:
    db: Session = request.state.db
    audit.record(db, principal.actor, action="auth.logout", category="security",
                 summary=f"{principal.user.full_name} signed out")
    db.commit()
    response.delete_cookie(_settings.auth_cookie_name, path="/")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
def logout_everywhere(request: Request, response: Response,
                      principal: Principal = Depends(get_principal)) -> Response:
    """Revoke every session for the current user by bumping their token version."""
    db: Session = request.state.db
    principal.user.token_version += 1
    audit.record(db, principal.actor, action="auth.logout_all", category="security",
                 summary=f"{principal.user.full_name} signed out of all sessions")
    db.commit()
    response.delete_cookie(_settings.auth_cookie_name, path="/")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=CurrentUser)
def me(request: Request, principal: Principal = Depends(get_principal)) -> CurrentUser:
    return _current_user(principal, request.state.db)


@router.put("/me/preferences", response_model=CurrentUser)
def update_preferences(data: PreferencesInput, request: Request,
                       principal: Principal = Depends(get_principal)) -> CurrentUser:
    db = request.state.db
    user = db.get(User, principal.user.id)
    if user.email_notifications != data.email_notifications:
        user.email_notifications = data.email_notifications
        audit.record(db, principal.actor, action="user.preferences_updated", category="security",
                     entity_type="user", entity_id=user.id,
                     summary="Email notifications switched "
                             + ("on" if data.email_notifications else "off"))
        db.commit()
        db.refresh(user)
    principal.user = user
    return _current_user(principal, db)


# --- Password links (public: the person isn't signed in yet) -------------------------------

@router.post("/password-link/inspect", response_model=PasswordTokenRead)
def inspect_password_link(payload: PasswordTokenInput, request: Request) -> PasswordTokenRead:
    _require_csrf(request)
    _limit(f"link:{_ip(request)}")
    with system_session() as db:
        try:
            return PasswordTokenRead(**accounts.inspect(db, payload.token))
        except accounts.InvalidLink:
            raise HTTPException(status.HTTP_410_GONE, detail=accounts.INVALID_LINK) from None


@router.post("/password-link/use", response_model=CurrentUser)
def use_password_link(payload: SetPasswordInput, request: Request,
                      response: Response) -> CurrentUser:
    _require_csrf(request)
    _limit(f"link:{_ip(request)}")
    with system_session() as db:
        try:
            user, token = accounts.set_password(
                db, payload.token, payload.password, ip_address=_ip(request),
                request_id=getattr(request.state, "request_id", None))
        except accounts.InvalidLink:
            raise HTTPException(status.HTTP_410_GONE, detail=accounts.INVALID_LINK) from None
        _set_session_cookie(response, token)
        principal = Principal(user=user, organisation_id=user.organisation_id,
                              permissions=frozenset(user.permission_codes),
                              actor=Actor(ActorType.USER, user.id, user.full_name,
                                          user.organisation_id))
        return _current_user(principal, db)


@router.post("/me/password", response_model=CurrentUser)
def change_password(data: ChangePasswordInput, request: Request, response: Response,
                    principal: Principal = Depends(get_principal)) -> CurrentUser:
    _limit(f"change:{principal.user.id}")
    db = request.state.db
    user = db.get(User, principal.user.id)
    token = accounts.change_password(db, principal.actor, user, current=data.current_password,
                                     new=data.new_password)
    _set_session_cookie(response, token)
    db.refresh(user)
    principal.user = user
    return _current_user(principal, db)


# --- Single sign-on (public: the person isn't signed in yet) -------------------------------

def _sso_cookie_path() -> str:
    return f"{_settings.api_v1_prefix}/auth/sso"


def _to_login(code: str) -> RedirectResponse:
    response = RedirectResponse(f"/login?sso_error={quote(code)}", status_code=303)
    response.delete_cookie(sso.STATE_COOKIE, path=_sso_cookie_path())
    return response


@router.post("/sso/discover", response_model=SsoDiscoverRead)
def sso_discover(payload: SsoDiscoverInput, request: Request) -> SsoDiscoverRead:
    _require_csrf(request)
    _limit(f"sso:{_ip(request)}")
    with system_session() as db:
        org = sso.find_for_email(db, payload.email)
        if org is None:
            raise NotFoundError("Single sign-on isn't set up for this email address. Sign in "
                                "with your password, or ask your administrator.",
                                code="sso_not_set_up")
        params = f"org={quote(org.slug)}&login_hint={quote(normalise_email(payload.email))}"
        if payload.next:
            params += f"&next={quote(sso.safe_next(payload.next))}"
        return SsoDiscoverRead(start_url=f"{_sso_cookie_path()}/start?{params}",
                               organisation_name=org.name)


@router.get("/sso/start")
def sso_start(request: Request, org: str = Query(max_length=80),
              next: str | None = Query(default=None, max_length=500),  # noqa: A002
              login_hint: str | None = Query(default=None, max_length=320)):
    _limit(f"sso:{_ip(request)}")
    with system_session() as db:
        try:
            url, cookie = sso.start(db, org, next_path=next, login_hint=login_hint)
        except sso.SsoFailure as f:
            log.warning("SSO start failed: %s", f.detail)
            return _to_login(f.code)
    response = RedirectResponse(url, status_code=303)
    response.set_cookie(sso.STATE_COOKIE, cookie, httponly=True,
                        secure=_settings.auth_cookie_secure, samesite="lax",
                        max_age=int(sso.STATE_TTL.total_seconds()), path=_sso_cookie_path())
    return response


@router.get("/sso/callback")
def sso_callback(request: Request, code: str | None = Query(default=None, max_length=4000),
                 state: str | None = Query(default=None, max_length=200),
                 error: str | None = Query(default=None, max_length=200)):
    _limit(f"sso:{_ip(request)}")
    with system_session() as db:
        try:
            done = sso.callback(db, code=code, state=state, error=error,
                                cookie=request.cookies.get(sso.STATE_COOKIE),
                                ip_address=_ip(request),
                                request_id=getattr(request.state, "request_id", None))
        except sso.SsoFailure as f:
            metrics.SIGN_INS.labels("sso", f.code).inc()
            return _to_login(f.code)
    metrics.SIGN_INS.labels("sso", "provisioned" if done.provisioned else "success").inc()
    response = RedirectResponse(sso.safe_next(done.next_path), status_code=303)
    response.delete_cookie(sso.STATE_COOKIE, path=_sso_cookie_path())
    _set_session_cookie(response, done.token)
    return response
