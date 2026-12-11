"""Authentication service."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import create_access_token, verify_password
from app.models import Organisation, User
from app.models.enums import ActorType
from app.services import audit, sso
from app.services.audit import Actor


class InvalidCredentials(Exception):
    pass


class SsoRequired(Exception):
    """The password was right, but the organisation signs in through its provider."""


def normalise_email(email: str) -> str:
    return email.strip().lower()


def authenticate(
    system_db: Session, *, email: str, password: str, ip_address: str | None,
    request_id: str | None,
) -> tuple[User, str]:
    """Verify credentials. ``system_db`` must bypass RLS: the tenant is not yet known."""
    user = system_db.scalar(select(User).where(User.email == normalise_email(email)))
    valid = verify_password(password, user.password_hash if user else None)
    if not user or not valid or not user.is_active:
        if user:
            audit.record(system_db, Actor(ActorType.USER, user.id, user.full_name,
                                          user.organisation_id, ip_address, request_id),
                         action="auth.login_failed", category="security",
                         summary=f"Failed sign-in attempt for {user.email}")
            system_db.commit()
        raise InvalidCredentials()
    org = system_db.get(Organisation, user.organisation_id)
    if not org or not org.is_active:
        raise InvalidCredentials()
    if sso.sso_required_for(system_db, user):
        audit.record(system_db, Actor(ActorType.USER, user.id, user.full_name,
                                      user.organisation_id, ip_address, request_id),
                     action="auth.login_refused", category="security",
                     summary=f"Password sign-in refused for {user.email}: single sign-on is "
                             "required")
        system_db.commit()
        raise SsoRequired()
    user.last_login_at = datetime.now(UTC)
    audit.record(system_db, Actor(ActorType.USER, user.id, user.full_name, user.organisation_id,
                                  ip_address, request_id),
                 action="auth.login", category="security", summary=f"{user.full_name} signed in")
    system_db.commit()
    token = create_access_token(user_id=user.id, org_id=user.organisation_id,
                                token_version=user.token_version)
    return user, token
