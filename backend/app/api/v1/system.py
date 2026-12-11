from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import func, or_, select, text

from app.api.deps import Principal, get_principal, require
from app.core import rate_limit
from app.database.migrations import schema_state
from app.database.session import SessionLocal
from app.models import Department, Organisation
from app.schemas.auth import OrganisationSummary
from app.services import dashboard, people
from app.services.capabilities import Capabilities, get_capabilities

router = APIRouter(tags=["system"])


def _database_ok() -> bool:
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001
        return False


@router.get("/health")
def health() -> dict:
    db_ok = _database_ok()
    limits = rate_limit.health()
    ok = db_ok and limits["ok"]
    return {"status": "ok" if ok else "degraded", "database": "ok" if db_ok else "unreachable",
            "rate_limits": limits["store"] if limits["ok"] else f"{limits['store']} unreachable"}


@router.get("/health/live")
def live() -> dict:
    """The process is up and answering. For restart decisions: checks nothing else."""
    return {"status": "ok"}


@router.get("/health/ready")
def ready() -> JSONResponse:
    """Whether this instance should receive traffic: the database answers and its schema
    matches this code. Redis being down doesn't count: rate limits carry on in-process."""
    db_ok = _database_ok()
    schema = schema_state() if db_ok else "unknown"
    ok = db_ok and schema in ("current", "ahead", "unchecked")
    return JSONResponse(status_code=200 if ok else 503, content={
        "status": "ready" if ok else "not_ready",
        "database": "ok" if db_ok else "unreachable", "schema": schema})


@router.get("/system/capabilities", response_model=Capabilities)
def capabilities(_: Principal = Depends(get_principal)) -> Capabilities:
    return get_capabilities()


@router.get("/organisations/current", response_model=OrganisationSummary)
def current_organisation(request: Request,
                         principal: Principal = Depends(require("organisation.read"))):
    return OrganisationSummary.model_validate(
        request.state.db.get(Organisation, principal.organisation_id))


@router.get("/dashboard/summary", response_model=dashboard.DashboardSummary, tags=["analytics"])
def dashboard_summary(request: Request,
                      principal: Principal = Depends(require("analytics.read"))):
    return dashboard.build_summary(request.state.db, principal.organisation_id)


class SearchHit(BaseModel):
    type: str
    id: str
    title: str
    subtitle: str | None
    href: str


@router.get("/search", response_model=list[SearchHit])
def global_search(request: Request, q: str = Query(min_length=2, max_length=100),
                  principal: Principal = Depends(get_principal)) -> list[SearchHit]:
    db = request.state.db
    hits: list[SearchHit] = []
    if principal.can("employees.read"):
        emps, _ = people.list_employees(db, principal.organisation_id, q=q, page_size=8)
        hits += [SearchHit(type="employee", id=str(e.id), title=e.full_name,
                           subtitle=f"{e.job_title} · {e.employee_number}",
                           href=f"/people/{e.id}") for e in emps]
    if principal.can("departments.read"):
        like = f"%{people.like_escape(q.strip().lower())}%"
        depts = db.scalars(select(Department).where(
            Department.organisation_id == principal.organisation_id,
            or_(func.lower(Department.name).like(like, escape="\\"),
                func.lower(Department.code).like(like, escape="\\")),
        ).limit(5))
        hits += [SearchHit(type="department", id=str(d.id), title=d.name, subtitle=d.code,
                           href=f"/people?department={d.id}") for d in depts]
    return hits
