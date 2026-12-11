"""Password hashing and session token primitives."""

import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.config import get_settings

_hasher = PasswordHasher()
# Used to equalise timing when the user does not exist.
_DUMMY_HASH = _hasher.hash("rayhr-timing-equaliser")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def create_access_token(*, user_id: uuid.UUID, org_id: uuid.UUID, token_version: int) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "org": str(org_id),
        "ver": token_version,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_ttl_minutes),
        "typ": "access",
    }
    return jwt.encode(
        payload, settings.jwt_secret.get_secret_value(), algorithm=settings.jwt_algorithm
    )


def decode_access_token(token: str) -> dict:
    settings = get_settings()
    payload = jwt.decode(
        token,
        settings.jwt_secret.get_secret_value(),
        algorithms=[settings.jwt_algorithm],
        options={"require": ["sub", "org", "exp", "ver"]},
    )
    if payload.get("typ") != "access":
        raise jwt.InvalidTokenError("wrong token type")
    return payload


# --- Password policy -----------------------------------------------------------------------

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256
_COMMON = {
    "password1234", "password12345", "passwordpassword", "123456789012", "qwertyuiop12",
    "qwertyuiopas", "letmein12345", "welcome12345", "iloveyou1234", "administrator",
    "changeme1234", "abcdefghijkl", "111111111111", "000000000000", "123412341234",
}


def password_problem(password: str, *, email: str = "", full_name: str = "") -> str | None:
    """Return why a new password is unacceptable, or None. Length over complexity rules,
    in line with NIST SP 800-63B: long passphrases are encouraged, obvious ones refused."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Use at most {MAX_PASSWORD_LENGTH} characters."
    lowered = password.lower()
    if lowered in _COMMON or len(set(lowered)) < 4:
        return "This password is too easy to guess. Try a longer phrase."
    local = email.split("@", 1)[0].lower()
    if (local and len(local) >= 4 and local in lowered) or (email and email.lower() in lowered):
        return "Don't use your email address in your password."
    name = full_name.replace(" ", "").lower()
    if name and len(name) >= 4 and name in lowered.replace(" ", ""):
        return "Don't use your name in your password."
    return None
