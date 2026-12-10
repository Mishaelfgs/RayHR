import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import Principal, require, require_any
from app.models.enums import CorrectionStatus
from app.schemas.attendance import (
    AbsenceReport,
    AttendanceSettings,
    ClockIn,
    ClockOut,
    CorrectionCreate,
    CorrectionRead,
    ManualRecord,
    MyStatus,
    ReasonInput,
    RecordRead,
    RecordUpdate,
    Timesheet,
)
from app.services import attendance as svc

router = APIRouter(prefix="/attendance", tags=["attendance"])
Reader = Depends(require_any("attendance.record", "attendance.read_all", "attendance.manage"))
Recorder = Depends(require("attendance.record"))
Manager = Depends(require("attendance.manage"))


def _corr(c, p: Principal) -> CorrectionRead:
    return CorrectionRead.model_validate(c).model_copy(update=svc.correction_extras(c, p.actor))


@router.get("/me", response_model=MyStatus)
def my_status(request: Request, principal: Principal = Reader):
    return svc.my_status(request.state.db, principal.actor)


@router.post("/clock-in", response_model=RecordRead, status_code=status.HTTP_201_CREATED)
def clock_in(payload: ClockIn, request: Request, principal: Principal = Recorder):
    return svc.clock_in(request.state.db, principal.actor, payload)


@router.post("/clock-out", response_model=RecordRead)
def clock_out(payload: ClockOut, request: Request, principal: Principal = Recorder):
    return svc.clock_out(request.state.db, principal.actor, payload)


@router.get("/records", response_model=list[RecordRead])
def list_records(request: Request, scope: Literal["mine", "team", "all"] = "mine",
                 employee_id: uuid.UUID | None = None, start: date | None = None,
                 end: date | None = None, open_only: bool = False,
                 principal: Principal = Reader):
    return svc.list_records(request.state.db, principal.actor, principal.permissions,
                            scope=scope, employee_id=employee_id, start=start, end=end,
                            open_only=open_only)


@router.post("/records", response_model=RecordRead, status_code=status.HTTP_201_CREATED)
def add_record(payload: ManualRecord, request: Request, principal: Principal = Manager):
    return svc.add_manual(request.state.db, principal.actor, payload)


@router.put("/records/{record_id}", response_model=RecordRead)
def update_record(record_id: uuid.UUID, payload: RecordUpdate, request: Request,
                  principal: Principal = Manager):
    return svc.update_record(request.state.db, principal.actor, record_id, payload)


@router.post("/records/{record_id}/delete", status_code=status.HTTP_204_NO_CONTENT)
def delete_record(record_id: uuid.UUID, payload: ReasonInput, request: Request,
                  principal: Principal = Manager):
    svc.delete_record(request.state.db, principal.actor, record_id, payload.reason)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/corrections", response_model=list[CorrectionRead])
def list_corrections(request: Request, scope: Literal["mine", "team"] = "mine",
                     status_: CorrectionStatus | None = Query(default=None, alias="status"),
                     principal: Principal = Reader):
    items = svc.list_corrections(request.state.db, principal.actor, principal.permissions,
                                 scope=scope, status=status_)
    return [_corr(c, principal) for c in items]


@router.post("/corrections", response_model=CorrectionRead, status_code=status.HTTP_201_CREATED)
def request_correction(payload: CorrectionCreate, request: Request,
                       principal: Principal = Recorder):
    return _corr(svc.request_correction(request.state.db, principal.actor, payload), principal)


@router.post("/corrections/{correction_id}/cancel", response_model=CorrectionRead)
def cancel_correction(correction_id: uuid.UUID, request: Request,
                      principal: Principal = Recorder):
    return _corr(svc.cancel_correction(request.state.db, principal.actor, correction_id),
                 principal)


@router.get("/timesheet/{employee_id}", response_model=Timesheet)
def timesheet(employee_id: uuid.UUID, request: Request, start: date | None = None,
              end: date | None = None, principal: Principal = Reader):
    return svc.timesheet(request.state.db, principal.actor, principal.permissions, employee_id,
                         start, end)


@router.get("/absences", response_model=AbsenceReport)
def absences(request: Request, start: date | None = None, end: date | None = None,
             principal: Principal = Reader):
    return svc.absence_report(request.state.db, principal.actor, principal.permissions,
                              start=start, end=end)


@router.get("/settings", response_model=AttendanceSettings)
def get_settings(request: Request, principal: Principal = Reader):
    return svc.get_settings(request.state.db, principal.actor.organisation_id)


@router.put("/settings", response_model=AttendanceSettings)
def update_settings(payload: AttendanceSettings, request: Request,
                    principal: Principal = Manager):
    return svc.update_settings(request.state.db, principal.actor, payload)
