"""Environment-based application configuration.

All credentials come from environment variables (or a local, git-ignored .env file).
Nothing secret is hard-coded here; development defaults are deliberately unusable
in production (see ``Settings.validate_for_production``).
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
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
    login_rate_limit_attempts: int = 5
    login_rate_limit_window_seconds: int = 60
    # Automation worker: seconds between passes when there was nothing to do.
    worker_poll_seconds: float = 5.0

    # CORS: the frontend normally proxies /api through Next.js, so this is only for
    # direct browser access during development.
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # AI (Phase 5). When absent, the AI layer reports itself as not configured.
    openai_api_key: SecretStr | None = None

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    def validate_for_production(self) -> None:
        if not self.is_production:
            return
        if self.jwt_secret.get_secret_value() == _DEV_SECRET or len(
            self.jwt_secret.get_secret_value()
        ) < 32:
            raise RuntimeError("RAYHR_JWT_SECRET must be set to a strong value in production")
        if not self.auth_cookie_secure:
            raise RuntimeError("RAYHR_AUTH_COOKIE_SECURE must be true in production")


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.validate_for_production()
    return settings
