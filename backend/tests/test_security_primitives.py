import uuid

import jwt
import pytest

from app.core.rate_limit import SlidingWindowLimiter
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_password_hash_roundtrip():
    h = hash_password("s3cret-pass")
    assert h != "s3cret-pass" and h.startswith("$argon2")
    assert verify_password("s3cret-pass", h)
    assert not verify_password("wrong", h)
    assert not verify_password("anything", None)
    assert not verify_password("anything", "not-a-hash")


def test_token_roundtrip_and_tamper_detection():
    uid, oid = uuid.uuid4(), uuid.uuid4()
    token = create_access_token(user_id=uid, org_id=oid, token_version=3)
    claims = decode_access_token(token)
    assert claims["sub"] == str(uid) and claims["org"] == str(oid) and claims["ver"] == 3
    header, payload, sig = token.split(".")
    with pytest.raises(jwt.PyJWTError):
        decode_access_token(f"{header}.{payload}.{sig[:-2]}xx")
    forged = jwt.encode({"sub": str(uid), "org": str(oid), "ver": 3, "exp": 9999999999,
                         "typ": "access"}, "attacker-secret", algorithm="HS256")
    with pytest.raises(jwt.PyJWTError):
        decode_access_token(forged)


def test_rate_limiter():
    limiter = SlidingWindowLimiter(2, 60)
    assert limiter.hit("k") and limiter.hit("k")
    assert not limiter.hit("k")
    assert limiter.hit("other")
    limiter.reset("k")
    assert limiter.hit("k")
