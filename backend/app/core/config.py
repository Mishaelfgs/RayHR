"""Environment-based application configuration.

All credentials come from environment variables (or a local, git-ignored .env file).
Nothing secret is hard-coded here; development defaults are deliberately unusable
in production (see ``Settings.validate_for_production``).
"""

import re
from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_SECRET = "dev-only-insecure-secret-change-me-0123456789"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="RAYHR_", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    app_name: str = "RayHR"
    api_v1_prefix: str = "/api/v1"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://rayhr:rayhr@localhost:5432/rayhr"

    # Auth
    jwt_secret: SecretStr = SecretStr(_DEV_SECRET)
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 12 * 60
    auth_cookie_name: str = "rayhr_session"
    auth_cookie_secure: bool = False  # must be True behind HTTPS in production
    login_rate_limit_attempts: int = 5  # per address and email
    login_rate_limit_window_seconds: int = 60
    # Per account, from any address: slows password guessing spread over many machines.
    login_account_attempts: int = 20
    login_account_window_seconds: int = 15 * 60
    # Requests per signed-in person per minute, across every endpoint.
    api_rate_limit_per_minute: int = Field(default=600, ge=10)

    # Encrypts stored integration secrets (the SSO client secret). A Fernet key:
    # python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    secrets_key: SecretStr | None = None

    # Rate-limit store. "auto": Redis when RAYHR_REDIS_URL is set, else this process only.
    # Production requires Redis unless "memory" is chosen for a single API instance.
    redis_url: SecretStr | None = None
    rate_limit_backend: Literal["auto", "redis", "memory"] = "auto"
    # Automation worker: seconds between passes when there was nothing to do.
    worker_poll_seconds: float = 5.0

    # Observability. Prometheus metrics are served at /metrics on the API's own port (not
    # under /api, so the web app never exposes them). With a token, scrapers must send
    # "Authorization: Bearer <token>"; in production /metrics is off without one.
    metrics_enabled: bool = True
    metrics_token: SecretStr | None = None
    # OpenTelemetry tracing: the base URL of an OTLP/HTTP collector, such as
    # http://otel-collector:4318. Empty means no tracing. Standard OTEL_EXPORTER_OTLP_*
    # variables (headers, certificates) still apply.
    otel_endpoint: str | None = None
    otel_sample_ratio: float = Field(default=1.0, ge=0, le=1)

    # Email. Unconfigured (no SMTP host or sender) means emails are recorded as not sent.
    # "log" writes emails to the worker log instead of sending them: development only.
    email_backend: Literal["smtp", "log"] = "smtp"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_timeout_seconds: float = 15.0
    email_from: str | None = None  # e.g. "RayHR <hr-notifications@example.com>"
    # Public address of the web app, used for links in emails.
    app_url: str = "http://localhost:3000"

    # CORS: the frontend normally proxies /api through Next.js, so this is only for
    # direct browser access during development.
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # AI (Phase 5). Without a key the assistant reports itself as not configured and
    # nothing is simulated. The key stays on the server and is never returned.
    # Any OpenAI-compatible provider works: leave ai_base_url empty for OpenAI, or set it
    # (with ai_model) for another, e.g. Google Gemini's OpenAI-compatible endpoint
    # https://generativelanguage.googleapis.com/v1beta/openai/ . RAYHR_OPENAI_API_KEY is
    # still read when RAYHR_AI_API_KEY isn't set.
    ai_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("RAYHR_AI_API_KEY", "RAYHR_OPENAI_API_KEY"))
    ai_base_url: str | None = None
    ai_model: str | None = None  # None: the Agents SDK's default model (OpenAI only)
    # Meaning-based policy search: an embedding model at the same provider, such as
    # text-embedding-3-small (OpenAI) or gemini-embedding-001 (Gemini). Empty: the policy
    # library uses keyword search only, and no document text is sent to the provider.
    ai_embedding_model: str | None = None
    # "auto": OpenAI's Responses API for OpenAI, Chat Completions for other providers.
    ai_api: Literal["auto", "responses", "chat_completions"] = "auto"
    ai_timeout_seconds: float = Field(default=60, gt=0, le=300)
    ai_max_turns: int = Field(default=12, ge=2, le=30)
    # Send traces of agent runs to OpenAI's tracing dashboard (OpenAI only). Off by
    # default: RayHR keeps its own run history, and traces would copy HR data elsewhere.
    ai_trace_export: bool = False

    # Text recognition (OCR) for scanned PDFs and images in the policy library, run on this
    # server with Tesseract and Poppler: nothing is sent anywhere. Languages are Tesseract
    # codes joined by "+", such as "eng" or "eng+fra", each with its language data
    # installed (the tesseract-ocr-<code> package). A page whose words Tesseract is less
    # confident in than ocr_min_confidence (percent) isn't searched.
    ocr_enabled: bool = True
    ocr_languages: str = "eng"
    ocr_max_pages: int = Field(default=50, ge=1, le=500)
    ocr_min_confidence: int = Field(default=55, ge=0, le=100)
    ocr_page_timeout_seconds: float = Field(default=60, gt=0, le=600)
    ocr_document_timeout_seconds: float = Field(default=600, gt=0, le=900)

    @field_validator("ocr_languages")
    @classmethod
    def _ocr_languages(cls, v: str) -> str:
        v = v.strip()
        if not re.match(r"^[A-Za-z_]{3,20}(\+[A-Za-z_]{3,20}){0,5}$", v):
            raise ValueError("RAYHR_OCR_LANGUAGES must be Tesseract language codes joined "
                             "by '+', such as eng or eng+fra")
        return v

    @field_validator("ai_api_key", "ai_base_url", "ai_model", "ai_embedding_model",
                     "redis_url", "secrets_key",
                     "metrics_token", "otel_endpoint", mode="before")
    @classmethod
    def _blank_is_unset(cls, v: object) -> object:
        # Docker Compose passes unset variables as empty strings.
        return None if isinstance(v, str) and not v.strip() else v

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def rate_limit_store(self) -> Literal["redis", "memory"]:
        if self.rate_limit_backend == "memory":
            return "memory"
        return "redis" if self.redis_url else "memory"

    def production_problems(self) -> list[str]:
        """Every setting that isn't safe for production (empty outside production)."""
        if not self.is_production:
            return []
        problems = []
        if self.jwt_secret.get_secret_value() == _DEV_SECRET or len(
            self.jwt_secret.get_secret_value()
        ) < 32:
            problems.append("RAYHR_JWT_SECRET must be set to a strong value in production")
        if not self.auth_cookie_secure:
            problems.append("RAYHR_AUTH_COOKIE_SECURE must be true in production")
        if self.email_backend == "log":
            problems.append("RAYHR_EMAIL_BACKEND=log is for development; use smtp")
        if self.rate_limit_backend == "redis" and not self.redis_url:
            problems.append("RAYHR_RATE_LIMIT_BACKEND=redis needs RAYHR_REDIS_URL")
        if self.rate_limit_backend == "auto" and not self.redis_url:
            problems.append(
                "Set RAYHR_REDIS_URL so rate limits hold across API instances, or set "
                "RAYHR_RATE_LIMIT_BACKEND=memory if exactly one API instance runs")
        if "*" in self.cors_origins:
            problems.append("RAYHR_CORS_ORIGINS can't be * when cookies are sent")
        if not self.app_url.startswith("https://"):
            problems.append("RAYHR_APP_URL must be an https:// address in production")
        if self.metrics_token and len(self.metrics_token.get_secret_value()) < 24:
            problems.append("RAYHR_METRICS_TOKEN must be at least 24 characters")
        if self.smtp_host and self.smtp_security == "none" and \
                self.smtp_host not in ("localhost", "127.0.0.1"):
            problems.append("RAYHR_SMTP_SECURITY=none is only allowed for a local relay")
        return problems

    def validate_for_production(self) -> None:
        if problems := self.production_problems():
            raise RuntimeError("; ".join(problems))

    @property
    def email_mode(self) -> Literal["smtp", "log", "not_configured"]:
        if self.email_backend == "log":
            return "log"
        return "smtp" if self.smtp_host and self.email_from else "not_configured"


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.validate_for_production()
    return settings
