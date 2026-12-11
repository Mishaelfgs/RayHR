"""Sliding-window rate limiting, shared across API instances through Redis.

With ``RAYHR_REDIS_URL`` set, every API replica counts against the same window, so a
limit holds however many instances run. Without it, counts live in this process only,
which is right for a single instance (and is what tests and local development use).

If Redis can't be reached, limiting carries on in-process rather than switching off,
and a warning is logged. Keys are hashed before they reach Redis, so email addresses
and IP addresses aren't stored there.
"""

import hashlib
import logging
import math
import threading
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass

from app.core import metrics
from app.core.config import get_settings

log = logging.getLogger("rayhr.rate_limit")

PREFIX = "rayhr:rl"

# KEYS[1] = window key. ARGV = window_ms, limit, member. Uses the Redis clock so every
# replica agrees on time. Returns {allowed (1/0), retry_after_ms}.
_LUA = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local window = tonumber(ARGV[1])
local limit = tonumber(ARGV[2])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - window)
if redis.call('ZCARD', KEYS[1]) >= limit then
  local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
  return {0, tonumber(oldest[2]) + window - now}
end
redis.call('ZADD', KEYS[1], now, ARGV[3])
redis.call('PEXPIRE', KEYS[1], window)
return {1, 0}
"""


@dataclass(frozen=True)
class Decision:
    allowed: bool
    retry_after: int = 0  # whole seconds until a slot frees up

    def __bool__(self) -> bool:
        return self.allowed


class _MemoryStore:
    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float) -> Decision:
        now = time.monotonic()
        with self._lock:
            q = self._events[key]
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                return Decision(False, max(1, math.ceil(q[0] + window - now)))
            q.append(now)
            return Decision(True)

    def reset(self, prefix: str, key: str | None) -> None:
        with self._lock:
            if key is not None:
                self._events.pop(key, None)
            else:
                for k in [k for k in self._events if k.startswith(prefix)]:
                    del self._events[k]


class _RedisStore:
    def __init__(self, url: str) -> None:
        import redis  # imported here so a memory-only setup needs no Redis client

        self._client = redis.Redis.from_url(url, socket_timeout=0.5, socket_connect_timeout=0.5,
                                            health_check_interval=30)
        self._script = self._client.register_script(_LUA)

    def hit(self, key: str, limit: int, window: float) -> Decision:
        allowed, retry_ms = self._script(keys=[key], args=[int(window * 1000), limit,
                                                           uuid.uuid4().hex])
        return Decision(bool(allowed), 0 if allowed else max(1, math.ceil(int(retry_ms) / 1000)))

    def reset(self, prefix: str, key: str | None) -> None:
        if key is not None:
            self._client.delete(key)
            return
        for k in self._client.scan_iter(match=f"{prefix}*", count=500):
            self._client.delete(k)

    def ping(self) -> bool:
        return bool(self._client.ping())


_store_lock = threading.Lock()
_memory = _MemoryStore()
_redis: _RedisStore | None = None
_redis_url: str | None = None
_last_warning = 0.0
_down_until = 0.0  # after a failure, skip Redis briefly so each request isn't slowed
RETRY_REDIS_AFTER = 15.0


def backend_name() -> str:
    """"redis" or "memory": which store the configuration selects."""
    return get_settings().rate_limit_store


def _redis_store(probe: bool = False) -> _RedisStore | None:
    global _redis, _redis_url
    settings = get_settings()
    if settings.rate_limit_store != "redis":
        return None
    url = settings.redis_url.get_secret_value() if settings.redis_url else None
    if not url:
        return None
    if not probe and time.monotonic() < _down_until:
        return None
    with _store_lock:
        if _redis is None or _redis_url != url:
            _redis, _redis_url = _RedisStore(url), url
        return _redis


def _warn(exc: Exception) -> None:
    global _last_warning, _down_until
    now = time.monotonic()
    _down_until = now + RETRY_REDIS_AFTER
    if now - _last_warning > 60:  # once a minute at most
        _last_warning = now
        log.warning("Redis unavailable for rate limiting (%s); limiting in-process instead",
                    exc.__class__.__name__)


def health() -> dict:
    """For the readiness check: which store is in use and whether it answers."""
    store = _redis_store(probe=True)
    if store is None:
        return {"store": "memory", "ok": True}
    try:
        ok = store.ping()
        if ok:
            _recovered()
        return {"store": "redis", "ok": ok}
    except Exception as exc:  # noqa: BLE001 - any client failure means "not reachable"
        return {"store": "redis", "ok": False, "error": exc.__class__.__name__}


def _recovered() -> None:
    global _down_until
    _down_until = 0.0


class SlidingWindowLimiter:
    """At most ``max_events`` per ``window_seconds`` for each key."""

    def __init__(self, max_events: int, window_seconds: float, name: str = "default") -> None:
        self.max_events = max_events
        self.window = window_seconds
        self.name = name

    def _key(self, key: str) -> str:
        return f"{PREFIX}:{self.name}:{hashlib.sha256(key.encode()).hexdigest()[:40]}"

    def hit(self, key: str) -> Decision:
        """Record an event; the result is falsy when the key is over its limit."""
        decision = self._hit(self._key(key))
        if not decision:
            metrics.RATE_LIMITED.labels(self.name).inc()
        return decision

    def _hit(self, k: str) -> Decision:
        store = _redis_store()
        if store is not None:
            try:
                return store.hit(k, self.max_events, self.window)
            except Exception as exc:  # noqa: BLE001 - fall back rather than stop limiting
                _warn(exc)
        return _memory.hit(k, self.max_events, self.window)

    def reset(self, key: str | None = None) -> None:
        k = self._key(key) if key is not None else None
        prefix = f"{PREFIX}:{self.name}:"
        _memory.reset(prefix, k)
        store = _redis_store()
        if store is not None:
            try:
                store.reset(prefix, k)
            except Exception as exc:  # noqa: BLE001
                _warn(exc)
