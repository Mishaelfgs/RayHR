import uuid

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import Principal, require, require_any
from app.models.enums import JobRunStatus, WorkflowRunStatus
from app.schemas.automation import (
    AutomationSummary,
    CancelRunInput,
    Catalogue,
    JobInfo,
    JobRunRead,
    ManualRunInput,
    RunDetail,
    RunRead,
    StepRunRead,
    WorkflowInput,
    WorkflowRead,
)
from app.schemas.common import Page
from app.services import automation as svc

router = APIRouter(prefix="/automation", tags=["automation"])
Reader = Depends(require_any("workflows.read", "workflows.manage"))
Manager = Depends(require("workflows.manage"))


def _wf(db, wf) -> WorkflowRead:
    return WorkflowRead.model_validate(wf).model_copy(update=svc.workflow_extras(db, wf))


def _run(run) -> RunRead:
    return RunRead.model_validate(run).model_copy(update=svc.run_extras(run))


def _detail(db, run) -> RunDetail:
    steps = [StepRunRead.model_validate(s) for s in svc.step_runs(db, run)]
    context = {k: v for k, v in run.context.items() if not k.startswith("_")}
    return RunDetail.model_validate(run).model_copy(
        update=svc.run_extras(run) | {"steps": steps, "context": context})


@router.get("/catalogue", response_model=Catalogue)
def get_catalogue(principal: Principal = Reader):
    return svc.catalogue()


@router.get("/summary", response_model=AutomationSummary)
def get_summary(request: Request, principal: Principal = Reader):
    return svc.summary(request.state.db, principal.actor)


@router.get("/workflows", response_model=list[WorkflowRead])
def list_workflows(request: Request, principal: Principal = Reader):
    db = request.state.db
    return [_wf(db, w) for w in svc.list_workflows(db, principal.actor)]


@router.post("/workflows", response_model=WorkflowRead, status_code=status.HTTP_201_CREATED)
def create_workflow(data: WorkflowInput, request: Request, principal: Principal = Manager):
    db = request.state.db
    return _wf(db, svc.create_workflow(db, principal.actor, data))


@router.get("/workflows/{workflow_id}", response_model=WorkflowRead)
def get_workflow(workflow_id: uuid.UUID, request: Request, principal: Principal = Reader):
    db = request.state.db
    return _wf(db, svc.get_workflow(db, principal.actor, workflow_id))


@router.put("/workflows/{workflow_id}", response_model=WorkflowRead)
def update_workflow(workflow_id: uuid.UUID, data: WorkflowInput, request: Request,
                    principal: Principal = Manager):
    db = request.state.db
    return _wf(db, svc.update_workflow(db, principal.actor, workflow_id, data))


@router.post("/workflows/{workflow_id}/activate", response_model=WorkflowRead)
def activate(workflow_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    return _wf(db, svc.set_active(db, principal.actor, workflow_id, True))


@router.post("/workflows/{workflow_id}/deactivate", response_model=WorkflowRead)
def deactivate(workflow_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    return _wf(db, svc.set_active(db, principal.actor, workflow_id, False))


@router.delete("/workflows/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workflow(workflow_id: uuid.UUID, request: Request, principal: Principal = Manager):
    svc.delete_workflow(request.state.db, principal.actor, workflow_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/workflows/{workflow_id}/run", response_model=RunDetail,
             status_code=status.HTTP_201_CREATED)
def run_now(workflow_id: uuid.UUID, data: ManualRunInput, request: Request,
            principal: Principal = Manager):
    db = request.state.db
    return _detail(db, svc.run_now(db, principal.actor, workflow_id, data.employee_id))


@router.get("/runs", response_model=Page[RunRead])
def list_runs(
    request: Request, workflow_id: uuid.UUID | None = None,
    status_: WorkflowRunStatus | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100),
    principal: Principal = Reader,
):
    items, total = svc.list_runs(request.state.db, principal.actor, workflow_id=workflow_id,
                                 status=status_, page=page, page_size=page_size)
    return Page(items=[_run(r) for r in items], total=total, page=page, page_size=page_size)


@router.get("/runs/{run_id}", response_model=RunDetail)
def get_run(run_id: uuid.UUID, request: Request, principal: Principal = Reader):
    db = request.state.db
    return _detail(db, svc.get_run(db, principal.actor, run_id))


@router.post("/runs/{run_id}/retry", response_model=RunDetail)
def retry(run_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    return _detail(db, svc.retry_run(db, principal.actor, run_id))


@router.post("/runs/{run_id}/cancel", response_model=RunDetail)
def cancel(run_id: uuid.UUID, data: CancelRunInput, request: Request,
           principal: Principal = Manager):
    db = request.state.db
    return _detail(db, svc.cancel(db, principal.actor, run_id, data.reason))


# --- Scheduled HR jobs --------------------------------------------------------------------

@router.get("/jobs", response_model=list[JobInfo])
def list_jobs(request: Request, principal: Principal = Reader):
    return svc.list_jobs(request.state.db, principal.actor)


@router.get("/jobs/runs", response_model=Page[JobRunRead])
def list_job_runs(
    request: Request, job: str | None = Query(default=None, max_length=40),
    status_: JobRunStatus | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1), page_size: int = Query(default=25, ge=1, le=100),
    principal: Principal = Reader,
):
    items, total = svc.list_job_runs(request.state.db, principal.actor, job_key=job,
                                     status=status_, page=page, page_size=page_size)
    return Page(items=[JobRunRead.model_validate(r) for r in items], total=total, page=page,
                page_size=page_size)


@router.post("/jobs/runs/{run_id}/retry", response_model=JobRunRead)
def retry_job_run(run_id: uuid.UUID, request: Request, principal: Principal = Manager):
    return svc.retry_job_run(request.state.db, principal.actor, run_id)
