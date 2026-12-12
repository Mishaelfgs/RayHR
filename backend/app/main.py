"""RayHR API application factory."""

import hmac
import logging
import time
import uuid

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from opentelemetry import trace

from app import __version__
from app.api.v1.router import api_router
from app.core import metrics
from app.core.config import get_settings
from app.core.errors import DomainError, RateLimitedError
from app.core.logging import configure_logging
from app.core.tracing import configure_tracing

logger = logging.getLogger("rayhr.api")


# The API only returns JSON and file downloads, so its pages may load nothing at all.
_API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"


def _security_headers(request: Request, response, production: bool, docs_path: str) -> None:
    h = response.headers
    h["X-Content-Type-Options"] = "nosniff"
    h["X-Frame-Options"] = "DENY"
    h["Referrer-Policy"] = "no-referrer"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    h["Cross-Origin-Resource-Policy"] = "same-origin"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    if not request.url.path.startswith(docs_path):
        h["Content-Security-Policy"] = _API_CSP
    # Responses carry personal data: don't let browsers or proxies keep copies.
    h.setdefault("Cache-Control", "no-store")
    if production:
        h["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"


def _route(request: Request) -> str:
    """The matched route's template, so labels never hold IDs or other values."""
    path = getattr(request.scope.get("route"), "path", None)
    if not path:
        return "unmatched"
    prefix = get_settings().api_v1_prefix
    if request.url.path.startswith(prefix) and not path.startswith(prefix):
        path = prefix + path  # templates of included routers lack the mount prefix
    return path


def _observe(request: Request, status: int, start: float) -> None:
    route = _route(request)
    metrics.HTTP_REQUESTS.labels(request.method, route, str(status)).inc()
    metrics.HTTP_DURATION.labels(request.method, route).observe(time.perf_counter() - start)


def _log_fields(request: Request, status: int, start: float) -> dict:
    principal = getattr(request.state, "principal", None)
    return {
        "request_id": request.state.request_id, "method": request.method,
        "path": request.url.path, "route": _route(request), "status": status,
        "duration_ms": round((time.perf_counter() - start) * 1000, 1),
        "org_id": str(principal.organisation_id) if principal else None,
        "user_id": str(principal.actor.id) if principal else None,
    }


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="RayHR API",
        version=__version__,
        description="RayHR — Your Intelligent People Operations Partner.",
        # The interactive API docs load scripts from a CDN, so they're off in production.
        openapi_url=None if settings.is_production else f"{settings.api_v1_prefix}/openapi.json",
        docs_url=None if settings.is_production else f"{settings.api_v1_prefix}/docs",
        redoc_url=None,
    )
    app.add_middleware(
        CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Authorization", "X-Requested-With"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = request_id[:64]
        trace.get_current_span().set_attribute("rayhr.request_id", request.state.request_id)
        start = time.perf_counter()
        metrics.HTTP_IN_PROGRESS.inc()
        try:
            response = await call_next(request)
        except Exception:
            # Unhandled: Starlette answers 500. Count and log it with the request id.
            _observe(request, 500, start)
            logger.exception("unhandled error", extra=_log_fields(request, 500, start))
            raise
        finally:
            metrics.HTTP_IN_PROGRESS.dec()
        response.headers["X-Request-ID"] = request.state.request_id
        _security_headers(request, response, settings.is_production,
                          f"{settings.api_v1_prefix}/docs")
        if request.url.path != "/metrics":
            _observe(request, response.status_code, start)
            # Health probes arrive every few seconds; keep them out of normal logs.
            probe = request.url.path.startswith(f"{settings.api_v1_prefix}/health")
            logger.log(logging.DEBUG if probe else logging.INFO, "request",
                       extra=_log_fields(request, response.status_code, start))
        return response

    @app.get("/metrics", include_in_schema=False)
    def prometheus_metrics(request: Request) -> Response:
        s = get_settings()
        if not s.metrics_enabled or (s.is_production and not s.metrics_token):
            return Response(status_code=404)
        if s.metrics_token:
            sent = request.headers.get("authorization", "")
            expected = f"Bearer {s.metrics_token.get_secret_value()}"
            if not hmac.compare_digest(sent.encode(), expected.encode()):
                return Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})
        body, content_type = metrics.render()
        return Response(body, media_type=content_type)

    @app.exception_handler(DomainError)
    async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
        db = getattr(request.state, "db", None)
        if db is not None:
            db.rollback()
        headers = ({"Retry-After": str(exc.retry_after)}
                   if isinstance(exc, RateLimitedError) else None)
        return JSONResponse(status_code=exc.status_code,
                            content={"detail": exc.message, "code": exc.code}, headers=headers)

    app.include_router(api_router, prefix=settings.api_v1_prefix)
    configure_tracing("rayhr-api", app=app)
    return app


app = create_app()
