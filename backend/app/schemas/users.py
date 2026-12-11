import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.enums import AccountTokenPurpose, EmailStatus
from app.schemas.common import ORMModel


class RoleRef(ORMModel):
    id: uuid.UUID
    key: str
    name: str
    is_system: bool


class EmployeeRef(BaseModel):
    id: uuid.UUID
    full_name: str
    employee_number: str
    job_title: str | None


class PendingLink(BaseModel):
    purpose: AccountTokenPurpose
    expires_at: datetime


class UserAdminRead(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    status: Literal["active", "invited", "deactivated"]
    roles: list[RoleRef]
    permissions: list[str]
    employee: EmployeeRef | None
    last_login_at: datetime | None
    created_at: datetime
    pending_link: PendingLink | None
    is_you: bool


class UserInvite(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    full_name: str = Field(min_length=1, max_length=200)
    role_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    employee_id: uuid.UUID | None = None


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    role_ids: list[uuid.UUID] | None = Field(default=None, max_length=20)
    employee_id: uuid.UUID | None = None


class LinkResult(BaseModel):
    """The link is shown once, so the administrator can pass it on if email isn't set up."""

    user: UserAdminRead
    link: str
    purpose: AccountTokenPurpose | Literal["sso"]  # sso: a sign-in address, not a secret
    expires_at: datetime | None
    email_status: EmailStatus


class PermissionRead(ORMModel):
    code: str
    description: str


class RoleRead(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    description: str | None
    is_system: bool
    permissions: list[str]
    active_users: int
    editable: bool
    reason_locked: str | None


class RoleInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    permission_codes: list[str] = Field(min_length=1, max_length=200)


class RoleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    permission_codes: list[str] | None = Field(default=None, max_length=200)


class PasswordTokenInput(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class PasswordTokenRead(BaseModel):
    purpose: AccountTokenPurpose
    email: str
    full_name: str
    organisation_name: str
    expires_at: datetime


class SetPasswordInput(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(min_length=1, max_length=256)


class ChangePasswordInput(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)
