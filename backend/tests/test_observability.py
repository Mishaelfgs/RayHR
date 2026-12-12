"""Metrics, health probes, structured logs, worker heartbeats and tracing."""

import json
import logging
import re

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.automation import worker
from app.automation.heartbeat import Heartbeat
from app.core import metrics
from app.core.config import get_settings
from app.core.logging import JsonFormatter
from app.database.session import system_session
from app.models import WorkerHeartbeat
from tests.conftest import PASSWORD

UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _scrape(client) -> str:
    metrics.workload.reset()
    r = client.get("/metrics")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/plain")
    return r.text


def _value(text: str, name: str, **labels) -> float:
    """The sample's value, or 0 if it isn't there yet."""
    want = ",".join(f'{k}="{v}"' for k, v in labels.items())
    series = f"{name}{{{want}}}" if labels else name
    for line in text.splitlines():
        if line.startswith(series + " "):
            return float(line.rsplit(" ", 1)[1])
    return 0.0


@pytest.fixture
def settings():
    s = get_settings()
    before = (s.metrics_token, s.environment, s.metrics_enabled)
    yield s
    s.metrics_token, s.environment, s.metrics_enabled = before


def test_requests_are_counted_by_route_template(client, make_tenant, login):
    t = make_tenant()
    c = login(t.users["hr_manager"])
    emp = t.employees[0]
    before = _scrape(c)
    route = "/api/v1/employees/{employee_id}"
    start = _value(before, "rayhr_http_requests_total", method="GET", route=route, status="200")
    assert c.get(f"/api/v1/employees/{emp.id}").status_code == 200
    c.get("/api/v1/no-such-thing/" + str(emp.id))
    text = _scrape(c)
    assert _value(text, "rayhr_http_requests_total", method="GET", route=route,
                  status="200") == start + 1
    assert _value(text, "rayhr_http_requests_total", method="GET", route="unmatched",
                  status="404") >= 1
    assert 'rayhr_http_request_duration_seconds_bucket{le="0.1",method="GET"' in text
    # No IDs, emails or other values in any label.
    assert not UUID_RE.search(text)
    assert "@" not in "".join(line for line in text.splitlines() if not line.startswith("#"))
    for name in ("rayhr_metrics_database_up 1.0", "rayhr_workflow_runs{status=\"queued\"}",
                 "rayhr_emails_pending{status=\"queued\"}", "rayhr_approvals_pending",
                 "rayhr_workers_alive", "process_cpu_seconds_total"):
        assert name in text, name


def test_metrics_token_and_production(client, settings):
    settings.metrics_token = SecretStr("t" * 32)
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    ok = client.get("/metrics", headers={"Authorization": f"Bearer {'t' * 32}"})
    assert ok.status_code == 200 and "rayhr_http_requests_total" in ok.text
    settings.metrics_token = None
    settings.environment = "production"
    assert client.get("/metrics").status_code == 404  # off in production without a token
    settings.environment = "test"
    settings.metrics_enabled = False
    assert client.get("/metrics").status_code == 404
    # Not part of the API, so the web app's /api proxy can never expose it.
    assert client.get("/api/v1/metrics").status_code == 404


def test_sign_ins_and_rate_limits_are_counted(client, make_tenant):
    t = make_tenant()
    user = t.users["employee"]
    start = _scrape(client)

    def count(text, outcome):
        return _value(text, "rayhr_sign_ins_total", method="password", outcome=outcome)

    client.post("/api/v1/auth/login", json={"email": user.email, "password": "wrong-one-1"})
    assert client.post("/api/v1/auth/login", json={"email": user.email,
                                                   "password": PASSWORD}).status_code == 200
    for i in range(6):
        client.post("/api/v1/auth/login", json={"email": user.email, "password": f"x-{i}"})
    text = _scrape(client)
    assert count(text, "invalid") >= count(start, "invalid") + 1
    assert count(text, "success") == count(start, "success") + 1
    assert count(text, "rate_limited") >= count(start, "rate_limited") + 1
    assert _value(text, "rayhr_rate_limited_total", limiter="login") > \
        _value(start, "rayhr_rate_limited_total", limiter="login")


def test_workload_metrics_survive_a_database_failure(client, monkeypatch):
    def broken():
        raise RuntimeError("database down")

    monkeypatch.setattr(metrics, "_workload", broken)
    text = _scrape(client)
    assert "rayhr_metrics_database_up 0.0" in text
    assert "rayhr_http_requests_total" in text  # the rest of the scrape still works


def test_health_probes(client, monkeypatch):
    assert client.get("/api/v1/health/live").json() == {"status": "ok"}
    r = client.get("/api/v1/health/ready")
    assert r.status_code == 200 and r.json() == {"status": "ready", "database": "ok",
                                                 "schema": "current"}
    from app.api.v1 import system
    monkeypatch.setattr(system, "schema_state", lambda: "behind")
    r = client.get("/api/v1/health/ready")
    assert r.status_code == 503 and r.json()["schema"] == "behind"
    # A newer release already migrated (rolling deploy): keep serving.
    monkeypatch.setattr(system, "schema_state", lambda: "ahead")
    assert client.get("/api/v1/health/ready").status_code == 200
    monkeypatch.setattr(system, "_database_ok", lambda: False)
    r = client.get("/api/v1/health/ready")
    assert r.status_code == 503 and r.json()["database"] == "unreachable"


def test_worker_heartbeat(client, monkeypatch, make_tenant, login):
    def alive():
        return _value(_scrape(client), "rayhr_workers_alive")

    before = alive()
    hb = Heartbeat()
    monkeypatch.setattr(worker, "tick", lambda **_: {"events": 0, "emails": 2})
    assert worker.run_pass(hb) == {"events": 0, "emails": 2}
    assert alive() == before + 1
    assert _value(_scrape(client), "rayhr_worker_last_pass_age_seconds") < 60

    def crash(**_):
        raise RuntimeError("boom")

    monkeypatch.setattr(worker, "tick", crash)
    assert worker.run_pass(hb) is None  # the worker carries on
    with system_session() as db:
        row = db.get(WorkerHeartbeat, hb.id)
        assert row.passes == 2 and row.failed_passes == 1 and row.last_error_at
        assert row.last_result == {"events": 0, "emails": 2}
    # Automation Studio can say when the worker was last seen.
    seen = login(make_tenant().users["org_admin"]).get("/api/v1/automation/summary").json()
    assert seen["worker_last_seen_at"] is not None
    hb.stop()
    assert alive() == before
    with system_session() as db:
        assert db.scalar(select(WorkerHeartbeat.stopped_at)
                         .where(WorkerHeartbeat.id == hb.id)) is not None


def test_json_logs_carry_extra_fields():
    record = logging.LogRecord("rayhr.test", logging.INFO, __file__, 1, "pass %s", ("done",),
                               None)
    record.request_id, record.emails = "abc123", 2
    line = json.loads(JsonFormatter().format(record))
    assert line["msg"] == "pass done" and line["request_id"] == "abc123" and line["emails"] == 2
    assert "trace_id" not in line  # no active span


def test_request_log_line(client, caplog):
    with caplog.at_level(logging.INFO, logger="rayhr.api"):
        r = client.get("/api/v1/system/capabilities", headers={"X-Request-ID": "req-42"})
    assert r.headers["X-Request-ID"] == "req-42"
    rec = next(x for x in caplog.records if getattr(x, "request_id", None) == "req-42")
    assert rec.route == "/api/v1/system/capabilities" and rec.status == 401
    assert rec.duration_ms >= 0


@pytest.fixture
def traced_app():
    """A separate app instance traced into memory, so other tests run untraced."""
    from opentelemetry import trace
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from app.core import tracing
    from app.main import create_app

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace._TRACER_PROVIDER_SET_ONCE._done = False  # tests only: allow a provider per test
    trace.set_tracer_provider(provider)
    tracing.instrument_libraries()
    app = create_app()
    tracing.instrument_app(app)
    with TestClient(app) as c:
        c.headers["X-Requested-With"] = "RayHR"
        yield c, exporter
    FastAPIInstrumentor.uninstrument_app(app)
    SQLAlchemyInstrumentor().uninstrument()
    HTTPXClientInstrumentor().uninstrument()


def test_traces_hold_no_query_strings_or_values(traced_app, make_tenant, caplog):
    client, exporter = traced_app
    t = make_tenant()
    user = t.users["employee"]
    with caplog.at_level(logging.INFO, logger="rayhr.api"):
        client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
        client.get("/api/v1/auth/sso/callback?code=SECRET-CODE-123&state=STATE-456",
                   follow_redirects=False)
    spans = exporter.get_finished_spans()
    names = {s.name for s in spans}
    assert any(n.startswith("POST /api/v1/auth/login") for n in names), names
    assert any(s.attributes.get("db.system") or s.attributes.get("db.system.name")
               for s in spans), "database queries are traced"
    dump = json.dumps([dict(s.attributes) for s in spans], default=str)
    for secret in ("SECRET-CODE-123", "STATE-456", PASSWORD, user.email):
        assert secret not in dump, secret
    server = [s for s in spans if s.name.startswith("GET /api/v1/auth/sso/callback")
              and s.kind.name == "SERVER"]
    assert server and server[0].attributes.get("rayhr.request_id")
    # Log lines written during a request carry its trace id.
    rec = next(x for x in caplog.records if getattr(x, "path", "") == "/api/v1/auth/login")
    line = json.loads(JsonFormatter().format(rec))
    assert len(line["trace_id"]) == 32 and len(line["span_id"]) == 16
