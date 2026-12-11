import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import Principal, require, require_any
from app.models import Employee, User
from app.schemas.common import Page
from app.schemas.users import (
    EmployeeRef,
    LinkResult,
    PendingLink,
    PermissionRead,
    RoleInput,
    RoleRead,
    RoleRef,
    RoleUpdate,
    UserAdminRead,
    UserInvite,
    UserUpdate,
)
from app.services import accounts
from app.services import users as svc

users_router = APIRouter(prefix="/users", tags=["users"])
roles_router = APIRouter(prefix="/roles", tags=["users"])
Reader = Depends(require_any("users.read", "users.manage"))
Manager = Depends(require("users.manage"))


def _caller(p: Principal) -> svc.Caller:
    return svc.Caller(actor=p.actor, permissions=p.permissions)


def _read(db, principal: Principal, user: User, pending=None) -> UserAdminRead:
    emp = db.get(Employee, user.employee_id) if user.employee_id else None
    if pending is None:
        pending = accounts.pending(db, [user.id]).get(user.id)
    return UserAdminRead(
        id=user.id, email=user.email, full_name=user.full_name, status=svc.status_of(user),
        roles=[RoleRef.model_validate(r) for r in sorted(user.roles, key=lambda r: r.name)],
        permissions=sorted(user.permission_codes),
        employee=EmployeeRef(id=emp.id, full_name=emp.full_name,
                             employee_number=emp.employee_number,
                             job_title=emp.job_title) if emp else None,
        last_login_at=user.last_login_at, created_at=user.created_at,
        pending_link=PendingLink(purpose=pending.purpose, expires_at=pending.expires_at)
        if pending else None,
        is_you=user.id == principal.user.id,
    )


def _link(db, principal: Principal, user: User, link: accounts.IssuedLink) -> LinkResult:
    t = link.token
    return LinkResult(user=_read(db, principal, user, t or False), link=link.url,
                      purpose=t.purpose if t else "sso", expires_at=t.expires_at if t else None,
                      email_status=link.email.status)


@users_router.get("", response_model=Page[UserAdminRead])
def list_users(
    request: Request, q: str | None = Query(default=None, max_length=100),
    status_: Literal["active", "invited", "deactivated"] | None = Query(default=None,
                                                                         alias="status"),
    role_id: uuid.UUID | None = None,
    page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100),
    principal: Principal = Reader,
):
    db = request.state.db
    items, total = svc.list_users(db, principal.organisation_id, q=q, status=status_,
                                  role_id=role_id, page=page, page_size=page_size)
    pending = accounts.pending(db, [u.id for u in items])
    return Page(items=[_read(db, principal, u, pending.get(u.id) or False) for u in items],
                total=total, page=page, page_size=page_size)


@users_router.get("/{user_id}", response_model=UserAdminRead)
def get_user(user_id: uuid.UUID, request: Request, principal: Principal = Reader):
    db = request.state.db
    return _read(db, principal, svc.get_user(db, principal.organisation_id, user_id))


@users_router.post("", response_model=LinkResult, status_code=status.HTTP_201_CREATED)
def invite_user(data: UserInvite, request: Request, principal: Principal = Manager):
    db = request.state.db
    user, link = svc.invite(db, _caller(principal), email=data.email, full_name=data.full_name,
                            role_ids=data.role_ids, employee_id=data.employee_id)
    return _link(db, principal, user, link)


@users_router.patch("/{user_id}", response_model=UserAdminRead)
def update_user(user_id: uuid.UUID, data: UserUpdate, request: Request,
                principal: Principal = Manager):
    db = request.state.db
    kwargs = {}
    if "employee_id" in data.model_fields_set:
        kwargs["employee_id"] = data.employee_id
    user = svc.update(db, _caller(principal), user_id, full_name=data.full_name,
                      role_ids=data.role_ids, **kwargs)
    return _read(db, principal, user)


@users_router.post("/{user_id}/deactivate", response_model=UserAdminRead)
def deactivate_user(user_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    return _read(db, principal, svc.deactivate(db, _caller(principal), user_id))


@users_router.post("/{user_id}/reactivate", response_model=UserAdminRead)
def reactivate_user(user_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    return _read(db, principal, svc.reactivate(db, _caller(principal), user_id))


@users_router.post("/{user_id}/password-link", response_model=LinkResult)
def send_password_link(user_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    user, link = svc.send_link(db, _caller(principal), user_id)
    return _link(db, principal, user, link)


@users_router.delete("/{user_id}/password-link", response_model=UserAdminRead)
def cancel_password_link(user_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    return _read(db, principal, svc.revoke_link(db, _caller(principal), user_id))


# --- Roles ---------------------------------------------------------------------------------

def _role(principal: Principal, role, count: int) -> RoleRead:
    codes = sorted(p.code for p in role.permissions)
    lacking = set(codes) - principal.permissions
    if role.is_system:
        reason = "Built-in role. Duplicate it to make your own version."
    elif not principal.can("users.manage"):
        reason = "You can view roles but not change them."
    elif lacking:
        reason = "It includes permissions you don't hold yourself."
    else:
        reason = None
    return RoleRead(id=role.id, key=role.key, name=role.name, description=role.description,
                    is_system=role.is_system, permissions=codes, active_users=count,
                    editable=reason is None, reason_locked=reason)


@roles_router.get("", response_model=list[RoleRead])
def list_roles(request: Request, principal: Principal = Reader):
    return [_role(principal, r, n)
            for r, n in svc.list_roles(request.state.db, principal.organisation_id)]


@roles_router.get("/permissions", response_model=list[PermissionRead])
def list_permissions(request: Request, principal: Principal = Reader):
    return svc.permission_catalogue(request.state.db)


def _role_count(db, principal: Principal, role_id: uuid.UUID) -> int:
    return dict((r.id, n) for r, n in svc.list_roles(db, principal.organisation_id)).get(
        role_id, 0)


@roles_router.post("", response_model=RoleRead, status_code=status.HTTP_201_CREATED)
def create_role(data: RoleInput, request: Request, principal: Principal = Manager):
    db = request.state.db
    role = svc.create_role(db, _caller(principal), name=data.name, description=data.description,
                           permission_codes=data.permission_codes)
    return _role(principal, role, 0)


@roles_router.patch("/{role_id}", response_model=RoleRead)
def update_role(role_id: uuid.UUID, data: RoleUpdate, request: Request,
                principal: Principal = Manager):
    db = request.state.db
    role = svc.update_role(db, _caller(principal), role_id, name=data.name,
                           description=data.description, permission_codes=data.permission_codes)
    return _role(principal, role, _role_count(db, principal, role.id))


@roles_router.delete("/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_role(role_id: uuid.UUID, request: Request, principal: Principal = Manager):
    svc.delete_role(request.state.db, _caller(principal), role_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
