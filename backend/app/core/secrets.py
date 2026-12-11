"""Encryption for secrets RayHR has to store and use later (an SSO client secret).

Uses Fernet (AES-128-CBC with HMAC-SHA256) under ``RAYHR_SECRETS_KEY``. Without the key,
nothing secret can be saved, and RayHR says so rather than storing it in the clear.
"""

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.errors import BusinessRuleError, ServiceUnavailableError

NOT_CONFIGURED = ("RAYHR_SECRETS_KEY isn't set on the server, so secrets can't be stored. "
                  "Generate one with: python -c \"from cryptography.fernet import Fernet; "
                  "print(Fernet.generate_key().decode())\"")


def configured() -> bool:
    return get_settings().secrets_key is not None


def _fernet() -> Fernet:
    key = get_settings().secrets_key
    if key is None:
        raise BusinessRuleError(NOT_CONFIGURED, code="secrets_key_missing")
    try:
        return Fernet(key.get_secret_value().encode())
    except ValueError:
        raise ServiceUnavailableError("RAYHR_SECRETS_KEY isn't a valid Fernet key") from None


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        raise ServiceUnavailableError(
            "A stored secret can't be decrypted: RAYHR_SECRETS_KEY has changed. Enter the "
            "secret again.") from None
