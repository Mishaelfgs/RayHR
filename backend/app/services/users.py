"""User and role administration.

Guards that apply to every change:

* **No escalation.** An administrator can only grant (or take away) permissions they hold
  themselves, and can't change an account or role that holds permissions they lack.
* **No lock-out.** The organisation always keeps at least one active account that can
  manage users, and nobody can deactivate themselves or change their own roles.
* **Revocation is immediate.** Deactivating an account ends its sessions and cancels any
  pending password link. Permission changes apply on the person's next request, because
  permissions are read from the database every time.

Every change is written to the audit trail.
"""

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import Select, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleError, ConflictError, NotFoundError, PermissionDeniedError
from app.models import AccountToken, Employee, Permission, Role, User, role_permissions, user_roles
from app.models.enums import AccountTokenPurpose
from app.services import accounts, audit, sso
from app.services.audit import Actor
from app.services.auth import normalise_email

ADMIN_PERMISSION = "users.manage"
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass
class Caller:
    actor: Actor
    permissions: frozenset[str]


def status_of(user: User) -> str:
    if not user.is_active:
        return "deactivated"
    if user.password_hash is None and user.last_login_at is None:
        return "invited"
    return "active"


# --- Guards --------------------------------------------------------------------------------

def _check_grantable(caller: Caller, codes: set[str], what: str) -> None:
    missing = sorted(codes - caller.permissions)
    if missing:
        raise PermissionDeniedError(
            f"You can't {what} because it includes permissions you don't hold yourself: "
            f"{', '.join(missing)}.", code="escalation")


def _roles(db: Session, org_id: uuid.UUID, role_ids: list[uuid.UUID]) -> list[Role]:
    ids = list(dict.fromkeys(role_ids))
    roles = list(db.scalars(select(Role).where(Role.organisation_id == org_id,
                                               Role.id.in_(ids)))) if ids else []
    if len(roles) != len(ids):
        raise NotFoundError("One of the chosen roles doesn't exist")
    return roles


def _codes(roles: list[Role]) -> set[str]:
    return {p.code for r in roles for p in r.permissions}


def managers_left(db: Session, org_id: uuid.UUID) -> int:
    """Active, usable accounts that can manage users."""
    return db.scalar(
        select(func.count(func.distinct(User.id)))
        .join(user_roles, user_roles.c.user_id == User.id)
        .join(role_permissions, role_permissions.c.role_id == user_roles.c.role_id)
        .join(Permission, Permission.id == role_permissions.c.permission_id)
        .where(User.organisation_id == org_id, User.is_active.is_(True),
               Permission.code == ADMIN_PERMISSION,
               or_(User.password_hash.is_not(None), User.last_login_at.is_not(None)))
    ) or 0


def _keep_an_admin(db: Session, org_id: uuid.UUID) -> None:
    db.flush()
    if managers_left(db, org_id) < 1:
        raise BusinessRuleError(
            "This would leave nobody able to manage users. Give another active account the "
            "users.manage permission first.", code="last_admin")


# --- Users ---------------------------------------------------------------------------------

def _user(db: Session, org_id: uuid.UUID, user_id: uuid.UUID, *, lock: bool = False) -> User:
    stmt = select(User).where(User.id == user_id, User.organisation_id == org_id)
    user = db.scalar(stmt.with_for_update() if lock else stmt)
    if not user:
        raise NotFoundError("User not found")
    return user


def list_users(db: Session, org_id: uuid.UUID, *, q: str | None, status: str | None,
               role_id: uuid.UUID | None, page: int, page_size: int
               ) -> tuple[list[User], int]:
    stmt: Select = select(User).where(User.organisation_id == org_id)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(User.full_name.ilike(like), User.email.ilike(like)))
    if status == "deactivated":
        stmt = stmt.where(User.is_active.is_(False))
    elif status == "invited":
        stmt = stmt.where(User.is_active.is_(True), User.password_hash.is_(None),
                          User.last_login_at.is_(None))
    elif status == "active":
        stmt = stmt.where(User.is_active.is_(True),
                          or_(User.password_hash.is_not(None), User.last_login_at.is_not(None)))
    if role_id:
        stmt = stmt.where(User.id.in_(select(user_roles.c.user_id)
                                      .where(user_roles.c.role_id == role_id)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = list(db.scalars(stmt.order_by(User.is_active.desc(), User.full_name)
                            .offset((page - 1) * page_size).limit(page_size)))
    return items, total


def get_user(db: Session, org_id: uuid.UUID, user_id: uuid.UUID) -> User:
    return _user(db, org_id, user_id)


def _employee(db: Session, org_id: uuid.UUID, employee_id: uuid.UUID | None,
              user_id: uuid.UUID | None) -> Employee | None:
    if employee_id is None:
        return None
    emp = db.scalar(select(Employee).where(Employee.id == employee_id,
                                           Employee.organisation_id == org_id))
    if not emp:
        raise NotFoundError("Employee not found")
    other = db.scalar(select(User).where(User.employee_id == employee_id))
    if other and other.id != user_id:
        raise ConflictError(f"{emp.full_name} is already linked to another account "
                            f"({other.email}).")
    return emp


def invite(db: Session, caller: Caller, *, email: str, full_name: str,
           role_ids: list[uuid.UUID], employee_id: uuid.UUID | None
           ) -> tuple[User, accounts.IssuedLink]:
    org_id = caller.actor.organisation_id
    email = normalise_email(email)
    full_name = full_name.strip()
    if not _EMAIL.match(email):
        raise BusinessRuleError("Enter a valid email address")
    if not full_name:
        raise BusinessRuleError("Enter the person's name")
    roles = _roles(db, org_id, role_ids)
    if not roles:
        raise BusinessRuleError("Choose at least one role")
    _check_grantable(caller, _codes(roles), "give these roles")
    emp = _employee(db, org_id, employee_id, None)
    # Emails are unique across RayHR; the unique constraint is the guard (other
    # organisations' accounts aren't visible here through row-level security).
    user = User(organisation_id=org_id, email=email, full_name=full_name, password_hash=None,
                is_active=True, roles=roles, employee_id=emp.id if emp else None)
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ConflictError("This email address already has a RayHR account.") from None
    if sso.sso_required_for(db, user):
        link = accounts.sso_welcome(db, caller.actor, user)
    else:
        link = accounts.issue(db, caller.actor, user, AccountTokenPurpose.INVITE)
    audit.record(db, caller.actor, action="user.invited", category="security",
                 entity_type="user", entity_id=user.id,
                 summary=f"Invited {full_name} ({email}) as {', '.join(r.name for r in roles)}",
                 details={"roles": [r.key for r in roles],
                          "employee_id": str(emp.id) if emp else None})
    db.commit()
    db.refresh(user)
    return user, link


_UNSET = object()


def update(db: Session, caller: Caller, user_id: uuid.UUID, *, full_name: str | None = None,
           role_ids: list[uuid.UUID] | None = None, employee_id=_UNSET) -> User:
    org_id = caller.actor.organisation_id
    user = _user(db, org_id, user_id, lock=True)
    changes: list[str] = []
    details: dict = {}
    if full_name is not None and full_name.strip() and full_name.strip() != user.full_name:
        details["full_name"] = {"from": user.full_name, "to": full_name.strip()}
        user.full_name = full_name.strip()
        changes.append("name")
    if role_ids is not None:
        roles = _roles(db, org_id, role_ids)
        if not roles:
            raise BusinessRuleError("Choose at least one role. To remove access, deactivate "
                                    "the account instead.")
        before = {r.id for r in user.roles}
        after = {r.id for r in roles}
        if before != after:
            if user.id == caller.actor.id:
                raise BusinessRuleError("You can't change your own roles. Ask another "
                                        "administrator.", code="self_change")
            _check_grantable(caller, _codes(user.roles), "change this account's roles")
            _check_grantable(caller, _codes(roles), "give these roles")
            details["roles"] = {"from": sorted(r.key for r in user.roles),
                                "to": sorted(r.key for r in roles)}
            user.roles = roles
            changes.append("roles")
            if user.is_active:
                _keep_an_admin(db, org_id)
    if employee_id is not _UNSET and employee_id != user.employee_id:
        emp = _employee(db, org_id, employee_id, user.id)
        details["employee_id"] = {"from": str(user.employee_id) if user.employee_id else None,
                                  "to": str(emp.id) if emp else None}
        user.employee_id = emp.id if emp else None
        changes.append("employee link")
    if not changes:
        return user
    if "roles" not in changes:
        _check_grantable(caller, _codes(user.roles), "change this account")
    audit.record(db, caller.actor, action="user.updated", category="security",
                 entity_type="user", entity_id=user.id,
                 summary=f"Updated {user.full_name}'s account: {', '.join(changes)}",
                 details=details)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("That employee is already linked to another account.") from None
    db.refresh(user)
    return user


def deactivate(db: Session, caller: Caller, user_id: uuid.UUID) -> User:
    org_id = caller.actor.organisation_id
    user = _user(db, org_id, user_id, lock=True)
    if user.id == caller.actor.id:
        raise BusinessRuleError("You can't deactivate your own account.", code="self_change")
    _check_grantable(caller, _codes(user.roles), "deactivate this account")
    if not user.is_active:
        return user
    user.is_active = False
    user.token_version += 1  # ends every session at once
    accounts.revoke_outstanding(db, user.id)
    _keep_an_admin(db, org_id)
    audit.record(db, caller.actor, action="user.deactivated", category="security",
                 entity_type="user", entity_id=user.id,
                 summary=f"Deactivated {user.full_name} ({user.email}) and ended their sessions")
    db.commit()
    db.refresh(user)
    return user


def reactivate(db: Session, caller: Caller, user_id: uuid.UUID) -> User:
    org_id = caller.actor.organisation_id
    user = _user(db, org_id, user_id, lock=True)
    _check_grantable(caller, _codes(user.roles), "reactivate this account")
    if user.is_active:
        return user
    user.is_active = True
    audit.record(db, caller.actor, action="user.reactivated", category="security",
                 entity_type="user", entity_id=user.id,
                 summary=f"Reactivated {user.full_name} ({user.email})")
    db.commit()
    db.refresh(user)
    return user


def send_link(db: Session, caller: Caller, user_id: uuid.UUID
              ) -> tuple[User, accounts.IssuedLink]:
    """A new invitation (no password yet) or a password reset link."""
    org_id = caller.actor.organisation_id
    user = _user(db, org_id, user_id, lock=True)
    if not user.is_active:
        raise BusinessRuleError("Reactivate the account before sending it a link.")
    if user.id == caller.actor.id:
        raise BusinessRuleError("Change your own password from Your account instead.",
                                code="self_change")
    _check_grantable(caller, _codes(user.roles), "send this account a password link")
    if sso.sso_required_for(db, user):
        raise BusinessRuleError("Your organisation signs in with single sign-on, so this "
                                "account doesn't use a RayHR password.", code="sso_required")
    purpose = (AccountTokenPurpose.INVITE if status_of(user) == "invited"
               else AccountTokenPurpose.RESET)
    link = accounts.issue(db, caller.actor, user, purpose)
    audit.record(db, caller.actor, action=f"user.{purpose.value}_link_issued",
                 category="security", entity_type="user", entity_id=user.id,
                 summary=(f"Sent {user.full_name} a new invitation link"
                          if purpose == AccountTokenPurpose.INVITE
                          else f"Issued {user.full_name} a password reset link"))
    db.commit()
    db.refresh(user)
    return user, link


def revoke_link(db: Session, caller: Caller, user_id: uuid.UUID) -> User:
    user = _user(db, caller.actor.organisation_id, user_id, lock=True)
    _check_grantable(caller, _codes(user.roles), "change this account")
    live = db.scalar(select(func.count()).select_from(AccountToken).where(
        AccountToken.user_id == user.id, AccountToken.used_at.is_(None),
        AccountToken.revoked_at.is_(None), AccountToken.expires_at > accounts.now_utc()))
    if live:
        accounts.revoke_outstanding(db, user.id)
        audit.record(db, caller.actor, action="user.link_revoked", category="security",
                     entity_type="user", entity_id=user.id,
                     summary=f"Cancelled {user.full_name}'s pending password link")
        db.commit()
    return user


# --- Roles ---------------------------------------------------------------------------------

def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:50]
    return s or "role"


def permission_catalogue(db: Session) -> list[Permission]:
    return list(db.scalars(select(Permission).order_by(Permission.code)))


def _permissions(db: Session, codes: list[str]) -> list[Permission]:
    wanted = set(codes)
    perms = list(db.scalars(select(Permission).where(Permission.code.in_(wanted))))
    unknown = wanted - {p.code for p in perms}
    if unknown:
        raise BusinessRuleError(f"Unknown permission: {', '.join(sorted(unknown))}")
    return sorted(perms, key=lambda p: p.code)


def list_roles(db: Session, org_id: uuid.UUID) -> list[tuple[Role, int]]:
    counts = dict(db.execute(
        select(user_roles.c.role_id, func.count())
        .join(User, User.id == user_roles.c.user_id)
        .where(User.organisation_id == org_id, User.is_active.is_(True))
        .group_by(user_roles.c.role_id)).all())
    roles = db.scalars(select(Role).where(Role.organisation_id == org_id)
                       .order_by(Role.is_system.desc(), Role.name))
    return [(r, counts.get(r.id, 0)) for r in roles]


def _role(db: Session, org_id: uuid.UUID, role_id: uuid.UUID) -> Role:
    role = db.scalar(select(Role).where(Role.id == role_id, Role.organisation_id == org_id)
                     .with_for_update())
    if not role:
        raise NotFoundError("Role not found")
    return role


def create_role(db: Session, caller: Caller, *, name: str, description: str | None,
                permission_codes: list[str]) -> Role:
    org_id = caller.actor.organisation_id
    name = name.strip()
    if not name:
        raise BusinessRuleError("Give the role a name")
    perms = _permissions(db, permission_codes)
    if not perms:
        raise BusinessRuleError("Choose at least one permission")
    _check_grantable(caller, {p.code for p in perms}, "create this role")
    if db.scalar(select(Role.id).where(Role.organisation_id == org_id,
                                       func.lower(Role.name) == name.lower())):
        raise ConflictError("A role with this name already exists")
    base = key = _slug(name)
    n = 2
    while db.scalar(select(Role.id).where(Role.organisation_id == org_id, Role.key == key)):
        key = f"{base}_{n}"
        n += 1
    role = Role(organisation_id=org_id, key=key, name=name,
                description=(description or "").strip() or None, is_system=False,
                permissions=perms)
    db.add(role)
    db.flush()
    audit.record(db, caller.actor, action="role.created", category="security",
                 entity_type="role", entity_id=role.id,
                 summary=f"Created role {name} with {len(perms)} permissions",
                 details={"permissions": [p.code for p in perms]})
    db.commit()
    db.refresh(role)
    return role


def update_role(db: Session, caller: Caller, role_id: uuid.UUID, *, name: str | None,
                description: str | None, permission_codes: list[str] | None) -> Role:
    org_id = caller.actor.organisation_id
    role = _role(db, org_id, role_id)
    if role.is_system:
        raise BusinessRuleError("Built-in roles can't be changed. Duplicate it to make your "
                                "own version.", code="system_role")
    held = {p.code for p in role.permissions}
    _check_grantable(caller, held, "change this role")
    details: dict = {}
    if name is not None and name.strip() and name.strip() != role.name:
        clash = db.scalar(select(Role.id).where(Role.organisation_id == org_id,
                                                func.lower(Role.name) == name.strip().lower(),
                                                Role.id != role.id))
        if clash:
            raise ConflictError("A role with this name already exists")
        details["name"] = {"from": role.name, "to": name.strip()}
        role.name = name.strip()
    if description is not None and (description.strip() or None) != role.description:
        details["description"] = True
        role.description = description.strip() or None
    if permission_codes is not None:
        perms = _permissions(db, permission_codes)
        if not perms:
            raise BusinessRuleError("Choose at least one permission")
        new = {p.code for p in perms}
        if new != held:
            if role in caller_roles(db, caller):
                raise BusinessRuleError("You can't change the permissions of a role you hold. "
                                        "Ask another administrator.", code="self_change")
            _check_grantable(caller, new, "give this role these permissions")
            details["permissions"] = {"added": sorted(new - held),
                                      "removed": sorted(held - new)}
            role.permissions = perms
            _keep_an_admin(db, org_id)
    if not details:
        return role
    audit.record(db, caller.actor, action="role.updated", category="security",
                 entity_type="role", entity_id=role.id, summary=f"Updated role {role.name}",
                 details=details)
    db.commit()
    db.refresh(role)
    return role


def caller_roles(db: Session, caller: Caller) -> list[Role]:
    me = db.get(User, caller.actor.id)
    return list(me.roles) if me else []


def delete_role(db: Session, caller: Caller, role_id: uuid.UUID) -> None:
    org_id = caller.actor.organisation_id
    role = _role(db, org_id, role_id)
    if role.is_system:
        raise BusinessRuleError("Built-in roles can't be deleted.", code="system_role")
    _check_grantable(caller, {p.code for p in role.permissions}, "delete this role")
    holders = db.scalar(select(func.count()).select_from(user_roles)
                        .where(user_roles.c.role_id == role.id)) or 0
    if holders:
        raise BusinessRuleError(
            f"{holders} account{'s' if holders != 1 else ''} still "
            f"{'have' if holders != 1 else 'has'} this role, including deactivated ones. "
            "Move them to another role first.", code="role_in_use")
    audit.record(db, caller.actor, action="role.deleted", category="security",
                 entity_type="role", entity_id=role.id, summary=f"Deleted role {role.name}",
                 details={"key": role.key, "permissions": sorted(p.code for p in role.permissions)})
    db.delete(role)
    db.commit()
