"""Request-scoped dependencies: database session, authenticated principal, permissions."""

import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.rate_limit import SlidingWindowLimiter
from app.core.security import decode_access_token
from app.database.session import SessionLocal
from app.models import User
from app.models.enums import ActorType
from app.services.audit import Actor

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_HEADER = "x-requested-with"


@dataclass
class Principal:
    user: User
    organisation_id: uuid.UUID
    permissions: frozenset[str]
    actor: Actor

    def can(self, permission: str) -> bool:
        return permission in self.permissions


api_limiter = SlidingWindowLimiter(get_settings().api_rate_limit_per_minute, 60, name="api")


def _unauthorized(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail=detail,
                         headers={"WWW-Authenticate": "Bearer"})


def _extract_token(request: Request) -> tuple[str | None, bool]:
    """Returns (token, from_cookie)."""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip(), False
    cookie = request.cookies.get(get_settings().auth_cookie_name)
    return cookie, True


def get_tenant_db(request: Request) -> Iterator[Session]:
    """A session whose transactions are scoped (via RLS) to the caller's organisation.

    The organisation is attached by ``get_principal`` before any query runs.
    """
    db = SessionLocal()
    request.state.db = db
    try:
        yield db
    finally:
        db.close()


def get_principal(request: Request, db: Session = Depends(get_tenant_db)) -> Principal:
    token, from_cookie = _extract_token(request)
    if not token:
        raise _unauthorized()
    if from_cookie and request.method not in SAFE_METHODS and not request.headers.get(CSRF_HEADER):
        # Cookie-authenticated state changes must carry a custom header, which browsers
        # will not send cross-site without a CORS preflight.
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Missing CSRF header")
    try:
        claims = decode_access_token(token)
        user_id = uuid.UUID(claims["sub"])
        org_id = uuid.UUID(claims["org"])
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise _unauthorized("Invalid or expired session") from exc

    db.info["org_id"] = org_id  # every subsequent transaction is RLS-scoped to this org
    user = db.get(User, user_id)  # RLS: returns None if the user is not in this org
    if (
        user is None
        or not user.is_active
        or user.organisation_id != org_id
        or user.token_version != claims["ver"]
    ):
        raise _unauthorized("Invalid or expired session")
    decision = api_limiter.hit(str(user.id))
    if not decision:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            detail="Too many requests. Please slow down and try again shortly.",
                            headers={"Retry-After": str(decision.retry_after)})

    actor = Actor(
        type=ActorType.USER, id=user.id, label=user.full_name, organisation_id=org_id,
        ip_address=request.client.host if request.client else None,
        request_id=getattr(request.state, "request_id", None),
    )
    principal = Principal(user=user, organisation_id=org_id,
                          permissions=frozenset(user.permission_codes), actor=actor)
    request.state.principal = principal
    return principal


def require(*permissions: str) -> Callable[..., Principal]:
    """Dependency factory: the caller must hold every listed permission."""

    def dependency(principal: Principal = Depends(get_principal)) -> Principal:
        missing = [p for p in permissions if not principal.can(p)]
        if missing:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                detail=f"Missing permission: {', '.join(missing)}")
        return principal

    return dependency


def require_any(*permissions: str) -> Callable[..., Principal]:
    """Dependency factory: the caller must hold at least one of the listed permissions."""

    def dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if not any(principal.can(p) for p in permissions):
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                detail=f"Missing permission: one of {', '.join(permissions)}")
        return principal

    return dependency
