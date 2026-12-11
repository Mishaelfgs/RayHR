import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class SsoConfigRead(BaseModel):
    issuer: str
    client_id: str
    has_client_secret: bool
    allowed_domains: list[str]
    enabled: bool
    required: bool
    provision_role_id: uuid.UUID | None
    last_success_at: datetime | None
    last_error: str | None
    last_error_at: datetime | None
    updated_at: datetime


class SsoRoleOption(BaseModel):
    id: uuid.UUID
    name: str


class SsoOverview(BaseModel):
    config: SsoConfigRead | None
    redirect_uri: str
    secrets_key_configured: bool
    provisioning_roles: list[SsoRoleOption]
    break_glass_accounts: int


class SsoConfigInput(BaseModel):
    issuer: str = Field(min_length=8, max_length=500)
    client_id: str = Field(min_length=1, max_length=255)
    # Omit to keep the stored secret; "" removes it (a public client).
    client_secret: str | None = Field(default=None, max_length=2000)
    allowed_domains: list[str] = Field(min_length=1, max_length=20)
    enabled: bool = False
    required: bool = False
    provision_role_id: uuid.UUID | None = None


class SsoCheck(BaseModel):
    ok: bool
    message: str


class SsoDiscoverInput(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    next: str | None = Field(default=None, max_length=500)


class SsoDiscoverRead(BaseModel):
    start_url: str
    organisation_name: str
