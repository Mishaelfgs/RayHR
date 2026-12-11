"""Password links: invitations and administrator-issued resets.

A link carries a random token. RayHR stores only its SHA-256 hash, so a database reader
cannot use a pending link. A link works once, expires, and is revoked when a newer link
is issued for the same person or the account is deactivated. Setting a password signs
the person out everywhere else (their token version moves on).
"""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import BusinessRuleError
from app.core.security import (
    create_access_token,
    hash_password,
    password_problem,
    verify_password,
)
from app.models import AccountToken, EmailMessage, Organisation, User
from app.models.enums import AccountTokenPurpose, ActorType
from app.services import audit
from app.services import email as email_svc
from app.services.audit import Actor

TTL = {AccountTokenPurpose.INVITE: timedelta(days=7),
       AccountTokenPurpose.RESET: timedelta(hours=24)}
INVALID_LINK = ("This link isn't valid any more. It may have been used, replaced by a newer "
                "link, or expired. Ask your administrator for a new one.")


class InvalidLink(Exception):
    pass


def now_utc() -> datetime:
    return datetime.now(UTC)


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def link_for(raw: str) -> str:
    # The token sits in the fragment, which browsers never send to a server, so it stays
    # out of access logs and Referer headers.
    return f"{get_settings().app_url.rstrip('/')}/set-password#token={raw}"


def revoke_outstanding(db: Session, user_id: uuid.UUID) -> None:
    db.execute(update(AccountToken)
               .where(AccountToken.user_id == user_id, AccountToken.used_at.is_(None),
                      AccountToken.revoked_at.is_(None))
               .values(revoked_at=now_utc()))


@dataclass
class IssuedLink:
    token: AccountToken | None  # None: the organisation signs in with SSO, no password
    url: str
    email: EmailMessage


def sso_welcome(db: Session, actor: Actor, user: User) -> IssuedLink:
    """For an organisation that requires single sign-on: no password link, just where to
    sign in. The caller commits."""
    revoke_outstanding(db, user.id)
    org = db.get(Organisation, user.organisation_id)
    org_name = org.name if org else "your organisation"
    url = f"{get_settings().app_url.rstrip('/')}/login?sso=1"
    body = (f"{actor.label} has created a RayHR account for you at {org_name}.\n\n"
            f"Sign in with your {org_name} account (single sign-on) here:\n{url}\n\n"
            f"Use this email address: {user.email}")
    msg = email_svc.enqueue_account_email(db, organisation_id=user.organisation_id, user=user,
                                          subject=f"You're invited to RayHR for {org_name}",
                                          body=body)
    db.flush()
    return IssuedLink(token=None, url=url, email=msg)


def issue(db: Session, actor: Actor, user: User, purpose: AccountTokenPurpose) -> IssuedLink:
    """Create a fresh link for ``user`` (revoking older ones) and queue it by email.
    The caller commits."""
    revoke_outstanding(db, user.id)
    raw = secrets.token_urlsafe(32)
    token = AccountToken(organisation_id=user.organisation_id, user_id=user.id, purpose=purpose,
                         token_hash=_hash(raw), expires_at=now_utc() + TTL[purpose],
                         created_by_user_id=actor.id if actor.type == ActorType.USER else None)
    db.add(token)
    url = link_for(raw)
    org = db.get(Organisation, user.organisation_id)
    org_name = org.name if org else "your organisation"
    if purpose == AccountTokenPurpose.INVITE:
        subject = f"You're invited to RayHR for {org_name}"
        body = (f"{actor.label} has created a RayHR account for you at {org_name}.\n\n"
                f"Choose your password here (the link works once and expires in 7 days):\n"
                f"{url}\n\nYou'll sign in with this email address.")
    else:
        subject = "Set a new RayHR password"
        body = (f"{actor.label} has issued a link for you to set a new RayHR password.\n\n"
                f"Set it here (the link works once and expires in 24 hours):\n{url}\n\n"
                f"Your current password keeps working until you set a new one.")
    msg = email_svc.enqueue_account_email(db, organisation_id=user.organisation_id, user=user,
                                          subject=subject, body=body)
    db.flush()
    return IssuedLink(token=token, url=url, email=msg)


def _valid(system_db: Session, raw: str) -> tuple[AccountToken, User, Organisation]:
    if not raw or len(raw) > 200:
        raise InvalidLink()
    token = system_db.scalar(select(AccountToken).where(AccountToken.token_hash == _hash(raw))
                             .with_for_update())
    if (token is None or token.used_at or token.revoked_at
            or token.expires_at <= now_utc()):
        raise InvalidLink()
    user = system_db.get(User, token.user_id)
    org = system_db.get(Organisation, token.organisation_id)
    if not user or not user.is_active or not org or not org.is_active:
        raise InvalidLink()
    return token, user, org


def inspect(system_db: Session, raw: str) -> dict:
    """What the set-password page shows before the person chooses a password."""
    token, user, org = _valid(system_db, raw)
    system_db.rollback()  # release the row lock; nothing changed
    return {"purpose": token.purpose, "email": user.email, "full_name": user.full_name,
            "organisation_name": org.name, "expires_at": token.expires_at}


def set_password(system_db: Session, raw: str, password: str, *, ip_address: str | None,
                 request_id: str | None) -> tuple[User, str]:
    """Use a link: set the password, sign out other sessions, and return a fresh session."""
    token, user, _ = _valid(system_db, raw)
    problem = password_problem(password, email=user.email, full_name=user.full_name)
    if problem:
        system_db.rollback()
        raise BusinessRuleError(problem, code="weak_password")
    now = now_utc()
    token.used_at = now
    revoke_outstanding(system_db, user.id)
    user.password_hash = hash_password(password)
    user.token_version += 1
    user.last_login_at = now
    actor = Actor(ActorType.USER, user.id, user.full_name, user.organisation_id, ip_address,
                  request_id)
    first = token.purpose == AccountTokenPurpose.INVITE
    audit.record(system_db, actor,
                 action="auth.invite_accepted" if first else "auth.password_reset",
                 category="security", entity_type="user", entity_id=user.id,
                 summary=(f"{user.full_name} accepted their invitation and set a password"
                          if first else f"{user.full_name} set a new password from a reset link"))
    system_db.commit()
    jwt_token = create_access_token(user_id=user.id, org_id=user.organisation_id,
                                    token_version=user.token_version)
    return user, jwt_token


def change_password(db: Session, actor: Actor, user: User, *, current: str, new: str) -> str:
    """Change your own password. Returns a new session token; other sessions end."""
    if not user.password_hash:
        raise BusinessRuleError("Your account has no password yet. Use your invitation link.")
    if not verify_password(current, user.password_hash):
        audit.record(db, actor, action="auth.password_change_failed", category="security",
                     entity_type="user", entity_id=user.id,
                     summary=f"{user.full_name} entered a wrong current password")
        db.commit()
        raise BusinessRuleError("Your current password isn't right.", code="wrong_password")
    if current == new:
        raise BusinessRuleError("Choose a password different from your current one.")
    problem = password_problem(new, email=user.email, full_name=user.full_name)
    if problem:
        raise BusinessRuleError(problem, code="weak_password")
    user.password_hash = hash_password(new)
    user.token_version += 1
    revoke_outstanding(db, user.id)
    audit.record(db, actor, action="auth.password_changed", category="security",
                 entity_type="user", entity_id=user.id,
                 summary=f"{user.full_name} changed their password and signed out other sessions")
    db.commit()
    return create_access_token(user_id=user.id, org_id=user.organisation_id,
                               token_version=user.token_version)


def pending(db: Session, user_ids: list[uuid.UUID]) -> dict[uuid.UUID, AccountToken]:
    """The live link, if any, for each user."""
    if not user_ids:
        return {}
    rows = db.scalars(select(AccountToken).where(
        AccountToken.user_id.in_(user_ids), AccountToken.used_at.is_(None),
        AccountToken.revoked_at.is_(None), AccountToken.expires_at > now_utc()))
    return {t.user_id: t for t in rows}
