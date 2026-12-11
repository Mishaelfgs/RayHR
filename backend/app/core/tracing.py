"""OpenTelemetry tracing, off unless ``RAYHR_OTEL_ENDPOINT`` names an OTLP/HTTP collector.

When on, each API request, database query, outgoing HTTP call (identity provider, AI
provider) and worker pass becomes a span, and log lines carry the trace id.

Spans hold no request or response bodies and no SQL parameter values. Query strings are
removed from URLs, because they can carry search terms and single sign-on codes.
"""

import logging
import re

from opentelemetry import trace

log = logging.getLogger("rayhr.tracing")

tracer = trace.get_tracer("rayhr")
_configured = False
_QUERY = re.compile(r"\?.*$")
_URL_KEYS = ("http.url", "url.full")
_TARGET_KEYS = ("http.target",)


def _scrub(span) -> None:  # noqa: ANN001
    """Drop query strings from the URL attributes the instrumentations set."""
    if not span.is_recording():
        return
    attrs = getattr(span, "attributes", None) or {}
    for key in _URL_KEYS + _TARGET_KEYS:
        value = attrs.get(key)
        if isinstance(value, str) and "?" in value:
            span.set_attribute(key, _QUERY.sub("", value))
    if attrs.get("url.query"):
        span.set_attribute("url.query", "[removed]")


def _server_request_hook(span, scope) -> None:  # noqa: ANN001
    _scrub(span)


def _client_request_hook(span, request) -> None:  # noqa: ANN001
    _scrub(span)


def configure_tracing(service_name: str, *, app=None) -> bool:  # noqa: ANN001
    """Set up tracing once per process. Returns whether tracing is on."""
    global _configured
    from app.core.config import get_settings

    settings = get_settings()
    if not settings.otel_endpoint:
        return False
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

    if not _configured:
        provider = TracerProvider(
            resource=Resource.create({"service.name": service_name,
                                      "deployment.environment": settings.environment}),
            sampler=ParentBased(TraceIdRatioBased(settings.otel_sample_ratio)))
        endpoint = settings.otel_endpoint.rstrip("/") + "/v1/traces"
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        trace.set_tracer_provider(provider)
        instrument_libraries()
        _configured = True
        log.info("tracing on", extra={"endpoint": endpoint, "service": service_name})
    if app is not None:
        instrument_app(app)
    return True


def instrument_libraries() -> None:
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

    from app.database.session import engine

    SQLAlchemyInstrumentor().instrument(engine=engine)
    HTTPXClientInstrumentor().instrument(request_hook=_client_request_hook)


def instrument_app(app) -> None:  # noqa: ANN001
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(
        app, excluded_urls="/metrics,/api/v1/health",
        server_request_hook=_server_request_hook,
        exclude_spans=["receive", "send"])  # ASGI internals: noise, not insight


def current_ids() -> tuple[str, str] | None:
    """(trace id, span id) of the active span, for log correlation."""
    ctx = trace.get_current_span().get_span_context()
    if not ctx.is_valid:
        return None
    return format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")
