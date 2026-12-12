"""Reports: the catalogue, previews, runs and downloads, schedules and custom reports.

Every endpoint needs ``reports.run``; each report also needs the permission that opens its
data (services.report_catalogue). A custom report needs what its standard report needs.
"""

import uuid

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import Principal, require
from app.schemas.reports import (
    CustomReportInput,
    CustomReportRead,
    Recipient,
    ReportDefinition,
    ReportPreview,
    RunInput,
    RunRead,
    ScheduleInput,
    ScheduleRead,
)
from app.services import reports as svc
from app.services.files import content_disposition

router = APIRouter(prefix="/reports", tags=["reports"])
Runner = Depends(require("reports.run"))


@router.get("/catalogue", response_model=list[ReportDefinition])
def catalogue(principal: Principal = Runner):
    """The reports this person can run."""
    return svc.catalogue(principal.permissions)


@router.post("/preview", response_model=ReportPreview)
def preview(payload: RunInput, request: Request, principal: Principal = Runner):
    """The first rows and the total, without producing a file."""
    return svc.preview(request.state.db, principal.actor, principal.permissions, payload)


@router.post("/runs", response_model=RunRead, status_code=status.HTTP_201_CREATED)
def run(payload: RunInput, request: Request, principal: Principal = Runner):
    row = svc.run(request.state.db, principal.actor, principal.permissions, payload)
    return svc.read_run(row)


@router.get("/runs", response_model=list[RunRead])
def runs(request: Request, report_key: str | None = None, schedule_id: uuid.UUID | None = None,
         custom_report_id: uuid.UUID | None = None,
         limit: int = Query(default=50, ge=1, le=200), principal: Principal = Runner):
    rows = svc.list_runs(request.state.db, principal.permissions, report_key=report_key,
                         schedule_id=schedule_id, custom_report_id=custom_report_id,
                         limit=limit)
    return [svc.read_run(r) for r in rows]


@router.get("/runs/{run_id}", response_model=RunRead)
def get_run(run_id: uuid.UUID, request: Request, principal: Principal = Runner):
    return svc.read_run(svc.get_run(request.state.db, principal.permissions, run_id))


@router.get("/runs/{run_id}/download")
def download(run_id: uuid.UUID, request: Request, principal: Principal = Runner):
    row, data = svc.download(request.state.db, principal.actor, principal.permissions, run_id)
    return Response(content=data, media_type=row.content_type, headers={
        "Content-Disposition": content_disposition(row.filename),
        "Cache-Control": "private, no-store",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    })


@router.get("/recipients", response_model=list[Recipient])
def recipients(report_key: str, request: Request, principal: Principal = Runner):
    """People who can receive a report: those who could run it themselves."""
    return svc.recipients(request.state.db, principal.organisation_id, principal.permissions,
                          report_key)


@router.get("/schedules", response_model=list[ScheduleRead])
def schedules(request: Request, principal: Principal = Runner):
    db = request.state.db
    return [svc.read_schedule(db, s, principal.permissions)
            for s in svc.list_schedules(db, principal.permissions)]


@router.post("/schedules", response_model=ScheduleRead, status_code=status.HTTP_201_CREATED)
def create_schedule(payload: ScheduleInput, request: Request, principal: Principal = Runner):
    db = request.state.db
    s = svc.create_schedule(db, principal.actor, principal.permissions, payload)
    return svc.read_schedule(db, s, principal.permissions)


@router.put("/schedules/{schedule_id}", response_model=ScheduleRead)
def update_schedule(schedule_id: uuid.UUID, payload: ScheduleInput, request: Request,
                    principal: Principal = Runner):
    """Whoever changes a schedule becomes its owner: it runs with their permissions."""
    db = request.state.db
    s = svc.update_schedule(db, principal.actor, principal.permissions, schedule_id, payload)
    return svc.read_schedule(db, s, principal.permissions)


@router.delete("/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_schedule(schedule_id: uuid.UUID, request: Request, principal: Principal = Runner):
    svc.delete_schedule(request.state.db, principal.actor, principal.permissions, schedule_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Custom reports ------------------------------------------------------------------------

@router.get("/custom", response_model=list[CustomReportRead])
def custom_reports(request: Request, principal: Principal = Runner):
    """Your own custom reports and those shared with you, for reports your role can run."""
    db = request.state.db
    return [svc.read_custom(db, c, principal.actor, principal.permissions)
            for c in svc.list_custom(db, principal.actor, principal.permissions)]


@router.post("/custom", response_model=CustomReportRead, status_code=status.HTTP_201_CREATED)
def create_custom(payload: CustomReportInput, request: Request, principal: Principal = Runner):
    db = request.state.db
    c = svc.create_custom(db, principal.actor, principal.permissions, payload)
    return svc.read_custom(db, c, principal.actor, principal.permissions)


@router.get("/custom/{custom_id}", response_model=CustomReportRead)
def get_custom(custom_id: uuid.UUID, request: Request, principal: Principal = Runner):
    db = request.state.db
    c = svc.get_custom(db, principal.actor, principal.permissions, custom_id)
    return svc.read_custom(db, c, principal.actor, principal.permissions)


@router.put("/custom/{custom_id}", response_model=CustomReportRead)
def update_custom(custom_id: uuid.UUID, payload: CustomReportInput, request: Request,
                  principal: Principal = Runner):
    db = request.state.db
    c = svc.update_custom(db, principal.actor, principal.permissions, custom_id, payload)
    return svc.read_custom(db, c, principal.actor, principal.permissions)


@router.delete("/custom/{custom_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_custom(custom_id: uuid.UUID, request: Request, principal: Principal = Runner):
    svc.delete_custom(request.state.db, principal.actor, principal.permissions, custom_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
