"""RayHR API application factory."""

import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import DomainError, RateLimitedError
from app.core.logging import configure_logging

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


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="RayHR API",
        version="0.1.0",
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
        start = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        _security_headers(request, response, settings.is_production,
                          f"{settings.api_v1_prefix}/docs")
        principal = getattr(request.state, "principal", None)
        logger.info(
            "request",
            extra={
                "request_id": request.state.request_id, "method": request.method,
                "path": request.url.path, "status": response.status_code,
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                "org_id": str(principal.organisation_id) if principal else None,
                "user_id": str(principal.actor.id) if principal else None,
            },
        )
        return response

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
    return app


app = create_app()
