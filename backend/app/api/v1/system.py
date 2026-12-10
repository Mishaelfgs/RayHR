from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, text

from app.api.deps import Principal, get_principal, require
from app.core.errors import ServiceUnavailableError
from app.database.session import SessionLocal
from app.models import Department, Organisation
from app.schemas.auth import OrganisationSummary
from app.services import dashboard, people
from app.services.capabilities import Capabilities, get_capabilities

router = APIRouter(tags=["system"])


@router.get("/health")
def health() -> dict:
    db_ok = True
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_ok = False
    return {"status": "ok" if db_ok else "degraded", "database": "ok" if db_ok else "unreachable"}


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


class AgentCommand(BaseModel):
    instruction: str = Field(min_length=1, max_length=4000)


@router.post("/agents/commands", tags=["agents"])
def submit_agent_command(payload: AgentCommand,
                         _: Principal = Depends(require("agents.use"))) -> dict:
    """Entry point for natural-language instructions.

    The orchestration layer is delivered in Phase 5. Until then this endpoint reports
    unavailability honestly rather than simulating an agent response.
    """
    raise ServiceUnavailableError(get_capabilities().ai.detail, code="ai_unavailable")
