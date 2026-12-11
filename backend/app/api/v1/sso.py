from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import select

from app.api.deps import Principal, require
from app.core import secrets as secret_box
from app.core.errors import NotFoundError
from app.database.session import system_session
from app.models import Role, SsoConfig
from app.schemas.sso import SsoCheck, SsoConfigInput, SsoConfigRead, SsoOverview, SsoRoleOption
from app.services import sso as svc

router = APIRouter(prefix="/sso", tags=["sso"])
Manager = Depends(require("organisation.manage"))


def _read(cfg: SsoConfig) -> SsoConfigRead:
    return SsoConfigRead(
        issuer=cfg.issuer, client_id=cfg.client_id,
        has_client_secret=cfg.client_secret_encrypted is not None,
        allowed_domains=list(cfg.allowed_domains or []), enabled=cfg.enabled,
        required=cfg.required, provision_role_id=cfg.provision_role_id,
        last_success_at=cfg.last_success_at, last_error=cfg.last_error,
        last_error_at=cfg.last_error_at, updated_at=cfg.updated_at)


def _overview(request: Request, principal: Principal) -> SsoOverview:
    db = request.state.db
    cfg = svc.get_config(db, principal.organisation_id)
    roles = db.scalars(select(Role).where(Role.organisation_id == principal.organisation_id)
                       .order_by(Role.name))
    options = [SsoRoleOption(id=r.id, name=r.name) for r in roles
               if not ({p.code for p in r.permissions} & svc.NOT_FOR_PROVISIONING)]
    return SsoOverview(config=_read(cfg) if cfg else None, redirect_uri=svc.redirect_uri(),
                       secrets_key_configured=secret_box.configured(),
                       provisioning_roles=options,
                       break_glass_accounts=svc.break_glass_accounts(db,
                                                                     principal.organisation_id))


@router.get("", response_model=SsoOverview)
def get_sso(request: Request, principal: Principal = Manager):
    return _overview(request, principal)


@router.put("", response_model=SsoOverview)
def save_sso(data: SsoConfigInput, request: Request, principal: Principal = Manager):
    with system_session() as system_db:  # domains must be unique across organisations
        svc.save_config(request.state.db, system_db, principal.actor, issuer=data.issuer,
                        client_id=data.client_id, client_secret=data.client_secret,
                        allowed_domains=data.allowed_domains, enabled=data.enabled,
                        required=data.required, provision_role_id=data.provision_role_id)
    return _overview(request, principal)


@router.post("/check", response_model=SsoCheck)
def check_sso(request: Request, principal: Principal = Manager):
    cfg = svc.get_config(request.state.db, principal.organisation_id)
    if not cfg:
        raise NotFoundError("Single sign-on isn't set up")
    result = svc.check_config(cfg)
    return SsoCheck(ok=result["ok"], message=result["message"])


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def delete_sso(request: Request, principal: Principal = Manager):
    svc.delete_config(request.state.db, principal.actor)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
