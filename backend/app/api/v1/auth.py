from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import CSRF_HEADER, Principal, get_principal
from app.core.config import get_settings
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
from app.services import audit
from app.services.audit import Actor
from app.services.auth import InvalidCredentials, authenticate, normalise_email

router = APIRouter(prefix="/auth", tags=["auth"])

_settings = get_settings()
login_limiter = SlidingWindowLimiter(_settings.login_rate_limit_attempts,
                                     _settings.login_rate_limit_window_seconds)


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
    key = f"{ip}:{normalise_email(payload.email)}"
    if not login_limiter.hit(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            detail="Too many sign-in attempts. Please wait a minute.")
    with system_session() as db:
        try:
            user, token = authenticate(db, email=payload.email, password=payload.password,
                                       ip_address=ip,
                                       request_id=getattr(request.state, "request_id", None))
        except InvalidCredentials:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                                detail="Invalid email or password") from None
        login_limiter.reset(key)
        response.set_cookie(
            _settings.auth_cookie_name, token, httponly=True, secure=_settings.auth_cookie_secure,
            samesite="lax", max_age=_settings.access_token_ttl_minutes * 60, path="/",
        )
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
