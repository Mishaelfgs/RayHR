import uuid

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.deps import Principal, require, require_any
from app.models.enums import RequisitionStatus, VacancyStatus
from app.schemas.common import Page
from app.schemas.recruitment import (
    ApplicationBrief,
    ApplicationCreate,
    ApplicationEventRead,
    ApplicationRead,
    CancelRequest,
    CandidateCreate,
    CandidateDetail,
    CandidateRead,
    CandidateUpdate,
    HireRequest,
    NoteCreate,
    RecruitmentSummary,
    RequisitionCreate,
    RequisitionRead,
    ScreeningOverview,
    ScreeningRead,
    StageMove,
    VacancyCreate,
    VacancyRead,
    VacancyStatusChange,
    VacancyUpdate,
)
from app.services import recruitment as svc
from app.services import screening

router = APIRouter(prefix="/recruitment", tags=["recruitment"])
Reader = Depends(require_any("recruitment.request", "recruitment.manage"))
Manager = Depends(require("recruitment.manage"))


def _req(db, r, p: Principal) -> RequisitionRead:
    return RequisitionRead.model_validate(r).model_copy(
        update=svc.requisition_extras(db, r, p.actor, p.permissions))


def _vac(db, v, p: Principal) -> VacancyRead:
    return VacancyRead.model_validate(v).model_copy(update=svc.vacancy_extras(db, v, p.permissions))


def _app(db, a, p: Principal) -> ApplicationRead:
    return ApplicationRead.model_validate(a).model_copy(
        update=svc.application_extras(db, a, p.permissions))


@router.get("/summary", response_model=RecruitmentSummary)
def summary(request: Request, principal: Principal = Reader):
    return svc.summary(request.state.db, principal.actor, principal.permissions)


# Requisitions -----------------------------------------------------------------------------

@router.get("/requisitions", response_model=Page[RequisitionRead])
def list_requisitions(request: Request, status_: RequisitionStatus | None = Query(
        default=None, alias="status"), page: int = Query(default=1, ge=1),
        page_size: int = Query(default=25, ge=1, le=100), principal: Principal = Reader):
    db = request.state.db
    items, total = svc.list_requisitions(db, principal.actor, principal.permissions,
                                         status=status_, page=page, page_size=page_size)
    return Page(items=[_req(db, r, principal) for r in items], total=total, page=page,
                page_size=page_size)


@router.post("/requisitions", response_model=RequisitionRead, status_code=status.HTTP_201_CREATED)
def create_requisition(payload: RequisitionCreate, request: Request,
                       principal: Principal = Depends(require("recruitment.request"))):
    db = request.state.db
    return _req(db, svc.create_requisition(db, principal.actor, payload), principal)


@router.get("/requisitions/{req_id}", response_model=RequisitionRead)
def get_requisition(req_id: uuid.UUID, request: Request, principal: Principal = Reader):
    db = request.state.db
    return _req(db, svc.get_requisition(db, principal.actor, principal.permissions, req_id),
                principal)


@router.post("/requisitions/{req_id}/cancel", response_model=RequisitionRead)
def cancel_requisition(req_id: uuid.UUID, payload: CancelRequest, request: Request,
                       principal: Principal = Reader):
    db = request.state.db
    req = svc.cancel_requisition(db, principal.actor, principal.permissions, req_id,
                                 payload.reason)
    return _req(db, req, principal)


# Vacancies --------------------------------------------------------------------------------

@router.get("/vacancies", response_model=list[VacancyRead])
def list_vacancies(request: Request, status_: VacancyStatus | None = Query(
        default=None, alias="status"), principal: Principal = Reader):
    db = request.state.db
    return [_vac(db, v, principal) for v in
            svc.list_vacancies(db, principal.actor, principal.permissions, status=status_)]


@router.post("/vacancies", response_model=VacancyRead, status_code=status.HTTP_201_CREATED)
def create_vacancy(payload: VacancyCreate, request: Request, principal: Principal = Manager):
    db = request.state.db
    return _vac(db, svc.create_vacancy(db, principal.actor, principal.permissions, payload),
                principal)


@router.get("/vacancies/{vacancy_id}", response_model=VacancyRead)
def get_vacancy(vacancy_id: uuid.UUID, request: Request, principal: Principal = Reader):
    db = request.state.db
    return _vac(db, svc.get_vacancy(db, principal.actor, principal.permissions, vacancy_id),
                principal)


@router.patch("/vacancies/{vacancy_id}", response_model=VacancyRead)
def update_vacancy(vacancy_id: uuid.UUID, payload: VacancyUpdate, request: Request,
                   principal: Principal = Manager):
    db = request.state.db
    vac = svc.update_vacancy(db, principal.actor, principal.permissions, vacancy_id, payload)
    return _vac(db, vac, principal)


@router.post("/vacancies/{vacancy_id}/status", response_model=VacancyRead)
def change_vacancy_status(vacancy_id: uuid.UUID, payload: VacancyStatusChange, request: Request,
                          principal: Principal = Manager):
    db = request.state.db
    vac = svc.change_vacancy_status(db, principal.actor, principal.permissions, vacancy_id,
                                    payload.action)
    return _vac(db, vac, principal)


@router.get("/vacancies/{vacancy_id}/applications", response_model=list[ApplicationRead])
def list_applications(vacancy_id: uuid.UUID, request: Request, principal: Principal = Reader):
    db = request.state.db
    return [_app(db, a, principal) for a in
            svc.list_applications(db, principal.actor, principal.permissions, vacancy_id)]


@router.post("/vacancies/{vacancy_id}/applications", response_model=ApplicationRead,
             status_code=status.HTTP_201_CREATED)
def add_application(vacancy_id: uuid.UUID, payload: ApplicationCreate, request: Request,
                    principal: Principal = Manager):
    db = request.state.db
    a = svc.add_application(db, principal.actor, principal.permissions, vacancy_id, payload)
    return _app(db, a, principal)


# Candidates (talent pool: recruiters only) ------------------------------------------------

@router.get("/candidates", response_model=Page[CandidateRead])
def list_candidates(request: Request, q: str | None = Query(default=None, max_length=100),
                    page: int = Query(default=1, ge=1),
                    page_size: int = Query(default=25, ge=1, le=100),
                    principal: Principal = Manager):
    items, total = svc.list_candidates(request.state.db, principal.organisation_id, q=q,
                                       page=page, page_size=page_size)
    return Page(items=items, total=total, page=page, page_size=page_size)


@router.post("/candidates", response_model=CandidateRead, status_code=status.HTTP_201_CREATED)
def create_candidate(payload: CandidateCreate, request: Request, principal: Principal = Manager):
    return svc.create_candidate(request.state.db, principal.actor, payload)


@router.get("/candidates/{cand_id}", response_model=CandidateDetail)
def get_candidate(cand_id: uuid.UUID, request: Request, principal: Principal = Manager):
    db = request.state.db
    cand = svc.get_candidate(db, principal.organisation_id, cand_id)
    return CandidateDetail.model_validate(cand).model_copy(update={"applications": [
        ApplicationBrief.model_validate(a) for a in svc.candidate_applications(db, cand.id)]})


@router.patch("/candidates/{cand_id}", response_model=CandidateRead)
def update_candidate(cand_id: uuid.UUID, payload: CandidateUpdate, request: Request,
                     principal: Principal = Manager):
    return svc.update_candidate(request.state.db, principal.actor, cand_id, payload)


# Applications -----------------------------------------------------------------------------

@router.get("/applications/{app_id}", response_model=ApplicationRead)
def get_application(app_id: uuid.UUID, request: Request, principal: Principal = Reader):
    db = request.state.db
    return _app(db, svc.get_application(db, principal.actor, principal.permissions, app_id),
                principal)


@router.get("/applications/{app_id}/events", response_model=list[ApplicationEventRead])
def application_events(app_id: uuid.UUID, request: Request, principal: Principal = Reader):
    return svc.application_events(request.state.db, principal.actor, principal.permissions,
                                  app_id)


@router.post("/applications/{app_id}/move", response_model=ApplicationRead)
def move_application(app_id: uuid.UUID, payload: StageMove, request: Request,
                     principal: Principal = Manager):
    db = request.state.db
    a = svc.move_application(db, principal.actor, principal.permissions, app_id, payload)
    return _app(db, a, principal)


@router.post("/applications/{app_id}/notes", status_code=status.HTTP_204_NO_CONTENT)
def add_note(app_id: uuid.UUID, payload: NoteCreate, request: Request,
             principal: Principal = Reader) -> None:
    """Hiring managers can record interview feedback on their own vacancies."""
    svc.add_note(request.state.db, principal.actor, principal.permissions, app_id, payload.note)


@router.post("/applications/{app_id}/hire", response_model=ApplicationRead)
def hire(app_id: uuid.UUID, payload: HireRequest, request: Request,
         principal: Principal = Depends(require("recruitment.manage", "recruitment.hire"))):
    db = request.state.db
    return _app(db, svc.hire(db, principal.actor, principal.permissions, app_id, payload),
                principal)


@router.get("/applications/{app_id}/screening", response_model=ScreeningOverview)
def screening_overview(app_id: uuid.UUID, request: Request, principal: Principal = Reader):
    """AI screening summaries for an application: advisory reading aids, never decisions."""
    return screening.overview(request.state.db, principal.actor, principal.permissions, app_id)


@router.post("/applications/{app_id}/screening", response_model=ScreeningRead,
             status_code=status.HTTP_201_CREATED)
def generate_screening(app_id: uuid.UUID, request: Request, principal: Principal = Manager):
    """Ask the AI for a summary of what this application shows against the vacancy. The
    candidate's name and contact details aren't sent; the summary can't move the
    application. Failed or withheld attempts are returned with their reason."""
    db = request.state.db
    row = screening.generate(db, principal.user, principal.actor, principal.permissions, app_id)
    return screening.read(row, row.input_digest)
