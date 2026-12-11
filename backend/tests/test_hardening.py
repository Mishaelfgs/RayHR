"""Shared rate limiting (Redis and in-process), throttles, headers and production checks."""

import os
import uuid

import pytest
from pydantic import SecretStr

from app.api.deps import api_limiter
from app.api.v1.auth import account_limiter
from app.core import rate_limit
from app.core.config import Settings, get_settings
from app.core.rate_limit import SlidingWindowLimiter
from tests.conftest import PASSWORD

REDIS_URL = os.environ.get("RAYHR_TEST_REDIS_URL")
needs_redis = pytest.mark.skipif(not REDIS_URL, reason="set RAYHR_TEST_REDIS_URL (CI does)")


@pytest.fixture
def redis_settings():
    s = get_settings()
    before = (s.redis_url, s.rate_limit_backend)
    s.redis_url, s.rate_limit_backend = SecretStr(REDIS_URL), "auto"
    yield s
    s.redis_url, s.rate_limit_backend = before


@pytest.fixture
def small(request):
    """Temporarily shrink a limiter's allowance."""
    changed = []

    def shrink(limiter: SlidingWindowLimiter, n: int):
        changed.append((limiter, limiter.max_events))
        limiter.max_events = n
        limiter.reset()

    yield shrink
    for limiter, n in changed:
        limiter.max_events = n
        limiter.reset()


def test_memory_decision_reports_retry_after():
    limiter = SlidingWindowLimiter(1, 30, name=f"t-{uuid.uuid4().hex[:6]}")
    first = limiter.hit("k")
    assert first and first.retry_after == 0
    second = limiter.hit("k")
    assert not second and 1 <= second.retry_after <= 30


@needs_redis
def test_redis_counts_are_shared_between_instances(redis_settings):
    name = f"t-{uuid.uuid4().hex[:6]}"
    # Two limiter objects with separate Redis clients stand in for two API replicas.
    a = SlidingWindowLimiter(3, 60, name=name)
    b = SlidingWindowLimiter(3, 60, name=name)
    other_client = rate_limit._RedisStore(REDIS_URL)
    assert a.hit("person@example.com") and b.hit("person@example.com")
    assert other_client.hit(a._key("person@example.com"), 3, 60)
    blocked = a.hit("person@example.com")
    assert not blocked and 1 <= blocked.retry_after <= 60
    assert b.hit("someone-else@example.com")
    # Nothing personal is stored in Redis keys.
    import redis

    keys = [k.decode() for k in redis.Redis.from_url(REDIS_URL).scan_iter(f"rayhr:rl:{name}:*")]
    assert len(keys) == 2 and not any("example.com" in k for k in keys)
    a.reset("person@example.com")
    assert b.hit("person@example.com")
    a.reset()
    assert not list(redis.Redis.from_url(REDIS_URL).scan_iter(f"rayhr:rl:{name}:*"))
    assert rate_limit.health() == {"store": "redis", "ok": True}


def test_unreachable_redis_still_limits():
    s = get_settings()
    before = (s.redis_url, s.rate_limit_backend)
    s.redis_url, s.rate_limit_backend = SecretStr("redis://127.0.0.1:1/0"), "auto"
    try:
        limiter = SlidingWindowLimiter(2, 60, name=f"t-{uuid.uuid4().hex[:6]}")
        assert limiter.hit("k") and limiter.hit("k")
        assert not limiter.hit("k")  # in-process limiting carries on
        assert rate_limit._down_until > 0  # and Redis is left alone for a while
        health = rate_limit.health()
        assert health["store"] == "redis" and not health["ok"]
    finally:
        s.redis_url, s.rate_limit_backend = before
        rate_limit._recovered()


def test_account_throttle_holds_even_with_the_right_password(make_tenant, client, small):
    t = make_tenant()
    user = t.users["employee"]
    small(account_limiter, 3)
    for _ in range(3):
        r = client.post("/api/v1/auth/login", json={"email": user.email, "password": "wrong"})
        assert r.status_code == 401
    r = client.post("/api/v1/auth/login", json={"email": user.email.upper(), "password": PASSWORD})
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
    account_limiter.reset()
    r = client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
    assert r.status_code == 200


def test_successful_sign_in_clears_the_account_count(make_tenant, client, small):
    t = make_tenant()
    user = t.users["employee"]
    small(account_limiter, 3)
    for _ in range(2):
        client.post("/api/v1/auth/login", json={"email": user.email, "password": "wrong"})
    assert client.post("/api/v1/auth/login",
                       json={"email": user.email, "password": PASSWORD}).status_code == 200
    for _ in range(2):
        assert client.post("/api/v1/auth/login",
                           json={"email": user.email, "password": "wrong"}).status_code == 401


def test_per_person_api_limit(make_tenant, login, small):
    t = make_tenant()
    c = login(t.users["employee"])
    small(api_limiter, 3)
    codes = [c.get("/api/v1/auth/me").status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    r = c.get("/api/v1/auth/me")
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
    # Another person isn't affected.
    other = login(t.users["hr_manager"])
    assert other.get("/api/v1/auth/me").status_code == 200


def test_security_headers(client):
    r = client.get("/api/v1/health")
    h = r.headers
    assert r.json()["rate_limits"] == get_settings().rate_limit_store  # "memory" or "redis"
    assert h["Content-Security-Policy"].startswith("default-src 'none'")
    assert h["Cache-Control"] == "no-store"
    assert h["X-Content-Type-Options"] == "nosniff" and h["X-Frame-Options"] == "DENY"
    assert h["Referrer-Policy"] == "no-referrer"
    assert "Strict-Transport-Security" not in h  # only in production


def _prod(**kw) -> Settings:
    base = dict(environment="production", jwt_secret=SecretStr("x" * 40),
                auth_cookie_secure=True, app_url="https://hr.example.com",
                redis_url=SecretStr("redis://redis:6379/0"))
    base.update(kw)
    return Settings(**base)


def test_production_checks():
    _prod().validate_for_production()
    _prod(redis_url=None, rate_limit_backend="memory").validate_for_production()
    bad = {
        "RAYHR_REDIS_URL": dict(redis_url=None),
        "needs RAYHR_REDIS_URL": dict(redis_url=None, rate_limit_backend="redis"),
        "can't be *": dict(cors_origins=["*"]),
        "https://": dict(app_url="http://hr.example.com"),
    }
    for message, kw in bad.items():
        with pytest.raises(RuntimeError, match=message):
            _prod(**kw).validate_for_production()
