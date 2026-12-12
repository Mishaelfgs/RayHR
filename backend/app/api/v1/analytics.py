"""Workforce analytics: figures, rule-based insights and optional AI briefings.

Figures need ``analytics.read``; each section beyond the workforce one also needs the
permission that shows that data in its own module (services.analytics).
"""

import uuid

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.deps import Principal, require
from app.schemas.analytics import Analytics, BriefingInput, BriefingOverview, BriefingRead
from app.services import analytics as svc
from app.services import briefings

router = APIRouter(prefix="/analytics", tags=["analytics"])
Reader = Depends(require("analytics.read"))
Months = Query(default=12, description=f"One of {', '.join(map(str, svc.PERIODS))}")


@router.get("", response_model=Analytics)
def workforce_analytics(request: Request, months: int = Months,
                        department_id: uuid.UUID | None = None, principal: Principal = Reader):
    """Every figure is a database query; insights come from fixed rules and show the
    figures they rest on."""
    return svc.build(request.state.db, principal.organisation_id, principal.permissions,
                     months=months, department_id=department_id)


@router.get("/briefings", response_model=BriefingOverview)
def briefing_overview(request: Request, months: int = Months,
                      department_id: uuid.UUID | None = None, principal: Principal = Reader):
    return briefings.overview(request.state.db, principal.user, principal.permissions,
                              months=months, department_id=department_id)


@router.post("/briefings", response_model=BriefingRead, status_code=status.HTTP_201_CREATED)
def generate_briefing(payload: BriefingInput, request: Request, principal: Principal = Reader):
    """Ask the AI to describe this view's figures. It sees only aggregates and must cite
    them; a briefing that states a number RayHR didn't work out is withheld."""
    db = request.state.db
    row = briefings.generate(db, principal.user, principal.actor, principal.permissions,
                             months=payload.months, department_id=payload.department_id)
    return briefings.read(row, row.input_digest)
