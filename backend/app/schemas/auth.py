import uuid

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class LoginRequest(BaseModel):
    # Plain string: sign-in should not reject accounts on reserved dev domains (.test).
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)


class OrganisationSummary(ORMModel):
    id: uuid.UUID
    name: str
    slug: str
    timezone: str
    country_code: str | None
    is_dev_fixture: bool


class RoleSummary(ORMModel):
    key: str
    name: str


class CurrentUser(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    employee_id: uuid.UUID | None
    organisation: OrganisationSummary
    roles: list[RoleSummary]
    permissions: list[str]
    email_notifications: bool


class PreferencesInput(BaseModel):
    email_notifications: bool
