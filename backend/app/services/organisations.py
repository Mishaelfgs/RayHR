"""Organisation provisioning: creates the org plus its default roles."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import PERMISSIONS, ROLE_TEMPLATES
from app.models import Organisation, Permission, Role


def ensure_permission_catalogue(db: Session) -> dict[str, Permission]:
    existing = {p.code: p for p in db.scalars(select(Permission))}
    for code, description in PERMISSIONS.items():
        if code not in existing:
            perm = Permission(code=code, description=description)
            db.add(perm)
            existing[code] = perm
        elif existing[code].description != description:
            existing[code].description = description
    db.flush()
    return existing


def provision_organisation(
    db: Session, *, name: str, slug: str, country_code: str | None = None,
    timezone: str = "UTC",
) -> Organisation:
    """Create an organisation with default system roles. Requires an RLS-bypass session."""
    perms = ensure_permission_catalogue(db)
    org = Organisation(name=name, slug=slug, country_code=country_code, timezone=timezone,
                       settings={})
    db.add(org)
    db.flush()
    for key, tpl in ROLE_TEMPLATES.items():
        db.add(Role(
            organisation_id=org.id, key=key, name=tpl["name"], description=tpl["description"],
            is_system=True, permissions=[perms[c] for c in sorted(tpl["permissions"])],
        ))
    db.flush()
    return org
