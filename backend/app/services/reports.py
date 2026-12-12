"""Reports: preview, run and download them, and schedule them.

- **Who.** A report needs ``reports.run`` and the permission that opens its data
  (services.report_catalogue). It runs as the person asking, through the same queries and
  services as the pages that show that data.
- **Runs.** Running a report stores its file for ``RETENTION_DAYS``. Anyone who could run
  the same report can see and download the run; every run and download is audited.
  Expired files are deleted by a daily job (app.automation.jobs).
- **Schedules** run weekly or monthly at a local hour in the organisation's time zone, with
  their owner's permissions, checked again each time. If the owner can no longer run the
  report the schedule pauses and says why. Recipients are told in RayHR and by email that
  the report is ready; the email carries a link, never the data, and the download checks
  their permissions again.
"""

import hashlib
import logging
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import metrics
from app.core.errors import BusinessRuleError, ConflictError, NotFoundError, PermissionDeniedError
from app.database.session import SessionLocal, system_session
from app.models import Department, Organisation, ReportFile, ReportRun, ReportSchedule, User
from app.models.enums import (
    ActorType,
    NotificationSeverity,
    ReportFormat,
    ReportFrequency,
    ReportRunStatus,
)
from app.schemas.reports import (
    PeriodOption,
    PersonRef,
    Recipient,
    ReportColumn,
    ReportDefinition,
    ReportParams,
    ReportPreview,
    RunInput,
    RunRead,
    ScheduleInput,
    ScheduleRead,
)
from app.services import audit, exports, notifications
from app.services import report_catalogue as cat
from app.services.audit import Actor

log = logging.getLogger("rayhr.reports")

RETENTION_DAYS = 30
PREVIEW_ROWS = 50
LEASE = timedelta(minutes=10)
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _now() -> datetime:
    return datetime.now(UTC)


def _tz(db: Session, org_id: uuid.UUID) -> tuple[ZoneInfo, str]:
    name = db.scalar(select(Organisation.timezone).where(Organisation.id == org_id)) or "UTC"
    try:
        return ZoneInfo(name), name
    except Exception:  # noqa: BLE001 - an unknown zone name must not stop reports
        return ZoneInfo("UTC"), "UTC"


def _today(db: Session, org_id: uuid.UUID) -> date:
    return _now().astimezone(_tz(db, org_id)[0]).date()


def _person(actor: Actor, what: str) -> None:
    if actor.type != ActorType.USER or actor.id is None:
        raise PermissionDeniedError(f"{what} needs a signed-in person")


# --- The catalogue -------------------------------------------------------------------------

def definition(r: cat.Report) -> ReportDefinition:
    return ReportDefinition(
        key=r.key, name=r.name, description=r.description, permission=r.permission,
        columns=[ReportColumn(key=c.key, label=c.label, kind=c.kind) for c in r.columns],
        default_period=r.period,
        periods=[PeriodOption(key=k, label=cat.PERIODS[k]) for k in r.periods] if r.period
        else [],
        max_days=r.max_days, department=r.department, former=r.former, notes=list(r.notes))


def catalogue(permissions: frozenset[str]) -> list[ReportDefinition]:
    return [definition(r) for r in cat.available(permissions)]


def _report(key: str, permissions: frozenset[str]) -> cat.Report:
    report = cat.get(key)
    if "reports.run" not in permissions or report.permission not in permissions:
        raise PermissionDeniedError(
            f"Running the {report.name.lower()} report needs reports.run and "
            f"{report.permission}")
    return report


def _context(db: Session, actor: Actor, permissions: frozenset[str], report: cat.Report,
             params: ReportParams, today: date, *, scheduled: bool = False,
             ) -> tuple[cat.Context, str, dict]:
    """Checks the parameters and returns the context, a title and the parameters to store."""
    stored: dict = {}
    start = end = None
    if report.period:
        preset = params.period or report.period
        if preset not in report.periods:
            raise BusinessRuleError(f"This report can't use the period {preset!r}")
        if scheduled and preset == "custom":
            raise BusinessRuleError("A schedule needs a period that moves with it, such as "
                                    "last month, not fixed dates")
        start, end = cat.resolve_period(preset, today, params.start, params.end)
        if report.max_days and (end - start).days + 1 > report.max_days:
            raise BusinessRuleError(f"This report covers at most {report.max_days} days")
        stored["period"] = preset
        if preset == "custom":
            stored |= {"start": start.isoformat(), "end": end.isoformat()}
    title = report.name
    if params.department_id:
        if not report.department:
            raise BusinessRuleError("This report can't be filtered by department")
        name = db.scalar(select(Department.name).where(
            Department.id == params.department_id,
            Department.organisation_id == actor.organisation_id))
        if name is None:
            raise NotFoundError("Department not found")
        stored["department_id"] = str(params.department_id)
        title = f"{report.name}, {name}"
    if params.include_former and report.former:
        stored["include_former"] = True
    ctx = cat.Context(db=db, actor=actor, permissions=permissions, today=today, start=start,
                      end=end, department_id=params.department_id,
                      include_former=bool(stored.get("include_former")))
    return ctx, title[:200], stored


def preview(db: Session, actor: Actor, permissions: frozenset[str],
            data: RunInput) -> ReportPreview:
    report = _report(data.report_key, permissions)
    today = _today(db, actor.organisation_id)
    ctx, title, _ = _context(db, actor, permissions, report, data.params, today)
    rows = cat.build(report, ctx)
    return ReportPreview(
        title=title, columns=definition(report).columns, rows=rows[:PREVIEW_ROWS],
        total_rows=len(rows), period_start=ctx.start, period_end=ctx.end, as_of=today)


# --- Runs ----------------------------------------------------------------------------------

def _slug(text_: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text_.lower()).strip("-")[:60] or "report"


def _filename(title: str, ctx: cat.Context, fmt: ReportFormat) -> str:
    when = f"{ctx.start}_to_{ctx.end}" if ctx.start else f"as-of-{ctx.today}"
    return f"{_slug(title)}_{when}.{fmt.value}"


def _produce(db: Session, actor: Actor, report: cat.Report, ctx: cat.Context, title: str,
             stored: dict, fmt: ReportFormat, *, requested_by: uuid.UUID | None,
             schedule: ReportSchedule | None = None,
             scheduled_for: datetime | None = None) -> ReportRun:
    rows = cat.build(report, ctx)
    columns = list(report.columns)
    data = (exports.to_xlsx(columns, rows, title=report.name) if fmt == ReportFormat.XLSX
            else exports.to_csv(columns, rows))
    now = _now()
    run = ReportRun(
        id=uuid.uuid4(), organisation_id=actor.organisation_id, report_key=report.key,
        title=title, params=stored, period_start=ctx.start, period_end=ctx.end, format=fmt,
        status=ReportRunStatus.SUCCEEDED, requested_by_user_id=requested_by,
        schedule_id=schedule.id if schedule else None, scheduled_for=scheduled_for,
        row_count=len(rows), filename=_filename(title, ctx, fmt),
        content_type=exports.XLSX_TYPE if fmt == ReportFormat.XLSX else exports.CSV_TYPE,
        size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), created_at=now,
        expires_at=now + timedelta(days=RETENTION_DAYS), delivered_to=[])
    db.add(run)
    db.flush()
    db.add(ReportFile(run_id=run.id, organisation_id=actor.organisation_id, data=data))
    audit.record(db, actor, action="reports.generated", category="reports",
                 summary=f"Ran the report {title!r} ({len(rows)} rows, {fmt.value.upper()})",
                 entity_type="report_run", entity_id=run.id,
                 details={"report": report.key, "params": stored, "format": fmt.value,
                          "rows": len(rows), "sha256": run.sha256,
                          "schedule_id": str(schedule.id) if schedule else None})
    return run


def run(db: Session, actor: Actor, permissions: frozenset[str], data: RunInput) -> ReportRun:
    _person(actor, "Running a report")
    report = _report(data.report_key, permissions)
    today = _today(db, actor.organisation_id)
    ctx, title, stored = _context(db, actor, permissions, report, data.params, today)
    row = _produce(db, actor, report, ctx, title, stored, data.format, requested_by=actor.id)
    db.commit()
    metrics.REPORT_RUNS.labels("person", "succeeded").inc()
    return get_run(db, permissions, row.id)


def _visible_keys(permissions: frozenset[str]) -> list[str]:
    return [r.key for r in cat.available(permissions)]


def get_run(db: Session, permissions: frozenset[str], run_id: uuid.UUID) -> ReportRun:
    row = db.get(ReportRun, run_id)
    if row is None or row.report_key not in _visible_keys(permissions):
        raise NotFoundError("Report run not found")
    return row


def list_runs(db: Session, permissions: frozenset[str], *, report_key: str | None = None,
              schedule_id: uuid.UUID | None = None, limit: int = 50) -> list[ReportRun]:
    keys = _visible_keys(permissions)
    if report_key:
        keys = [k for k in keys if k == report_key]
    if not keys:
        return []
    stmt = select(ReportRun).where(ReportRun.report_key.in_(keys))
    if schedule_id:
        stmt = stmt.where(ReportRun.schedule_id == schedule_id)
    return list(db.scalars(stmt.order_by(ReportRun.created_at.desc()).limit(min(limit, 200))))


def read_run(row: ReportRun) -> RunRead:
    report = cat.REPORTS.get(row.report_key)
    return RunRead(
        id=row.id, report_key=row.report_key, report_name=report.name if report else
        row.report_key, title=row.title, params=row.params, period_start=row.period_start,
        period_end=row.period_end, format=row.format, status=row.status,
        row_count=row.row_count, filename=row.filename, size_bytes=row.size_bytes,
        error=row.error,
        requested_by=PersonRef(id=row.requested_by.id, name=row.requested_by.full_name)
        if row.requested_by else None,
        schedule=PersonRef(id=row.schedule.id, name=row.schedule.name) if row.schedule else None,
        delivered_to=row.delivered_to or [], created_at=row.created_at,
        expires_at=row.expires_at,
        can_download=row.status == ReportRunStatus.SUCCEEDED)


def download(db: Session, actor: Actor, permissions: frozenset[str],
             run_id: uuid.UUID) -> tuple[ReportRun, bytes]:
    _person(actor, "Downloading a report")
    row = get_run(db, permissions, run_id)
    if row.status == ReportRunStatus.EXPIRED:
        raise NotFoundError(f"This report's file was deleted after {RETENTION_DAYS} days. "
                            "Run the report again.")
    data = db.scalar(select(ReportFile.data).where(ReportFile.run_id == row.id))
    if row.status != ReportRunStatus.SUCCEEDED or data is None:
        raise NotFoundError("This run has no file to download")
    audit.record(db, actor, action="reports.downloaded", category="reports",
                 summary=f"Downloaded the report {row.title!r} ({row.row_count} rows)",
                 entity_type="report_run", entity_id=row.id,
                 details={"report": row.report_key, "format": row.format.value,
                          "sha256": row.sha256})
    db.commit()
    return row, data


def expire(db: Session, org_id: uuid.UUID, now: datetime) -> int:
    """Delete the files of runs past their retention date (the daily job)."""
    ids = list(db.scalars(select(ReportRun.id).where(
        ReportRun.organisation_id == org_id, ReportRun.status == ReportRunStatus.SUCCEEDED,
        ReportRun.expires_at < now)))
    if ids:
        db.execute(delete(ReportFile).where(ReportFile.run_id.in_(ids)))
        db.execute(update(ReportRun).where(ReportRun.id.in_(ids))
                   .values(status=ReportRunStatus.EXPIRED))
    return len(ids)


# --- Schedules -----------------------------------------------------------------------------

def next_occurrence(s: ReportSchedule, tz: ZoneInfo, after: datetime) -> datetime:
    """The first time strictly after ``after`` that the schedule falls on, in UTC."""
    local = after.astimezone(tz).date()
    for i in range(0, 62):
        day = local + timedelta(days=i)
        if s.frequency == ReportFrequency.WEEKLY and day.weekday() != s.weekday:
            continue
        if s.frequency == ReportFrequency.MONTHLY and day.day != s.day_of_month:
            continue
        moment = datetime(day.year, day.month, day.day, s.hour, tzinfo=tz).astimezone(UTC)
        if moment > after:
            return moment
    raise AssertionError("a weekly or monthly schedule always falls within 62 days")


def _eligible(user: User, report: cat.Report) -> bool:
    codes = user.permission_codes
    return user.is_active and "reports.run" in codes and report.permission in codes


def recipients(db: Session, org_id: uuid.UUID, permissions: frozenset[str],
               report_key: str) -> list[Recipient]:
    """People who may receive this report: active, and able to run it themselves."""
    report = _report(report_key, permissions)
    users = db.scalars(select(User).where(User.organisation_id == org_id, User.is_active)
                       .order_by(User.full_name))
    return [Recipient(id=u.id, name=u.full_name, email=u.email) for u in users
            if _eligible(u, report)]


def _check_recipients(db: Session, org_id: uuid.UUID, report: cat.Report,
                      ids: list[uuid.UUID]) -> None:
    users = {u.id: u for u in db.scalars(select(User).where(User.organisation_id == org_id,
                                                            User.id.in_(ids)))}
    missing = [str(i) for i in ids if i not in users]
    if missing:
        raise NotFoundError("A recipient wasn't found in this organisation")
    unable = [users[i].full_name for i in ids if not _eligible(users[i], report)]
    if unable:
        raise BusinessRuleError(
            f"{', '.join(unable)} can't run the {report.name.lower()} report themselves, so "
            "they can't receive it")


def _visible_schedule(db: Session, permissions: frozenset[str], schedule_id: uuid.UUID,
                      *, lock: bool = False) -> ReportSchedule:
    stmt = select(ReportSchedule).where(ReportSchedule.id == schedule_id)
    if lock:
        stmt = stmt.with_for_update(of=ReportSchedule)
    s = db.scalar(stmt)
    if s is None or s.report_key not in _visible_keys(permissions):
        raise NotFoundError("Schedule not found")
    return s


def list_schedules(db: Session, permissions: frozenset[str]) -> list[ReportSchedule]:
    keys = _visible_keys(permissions)
    if not keys:
        return []
    return list(db.scalars(select(ReportSchedule).where(ReportSchedule.report_key.in_(keys))
                           .order_by(ReportSchedule.name)))


def read_schedule(db: Session, s: ReportSchedule, permissions: frozenset[str]) -> ScheduleRead:
    report = cat.REPORTS.get(s.report_key)
    ids = [uuid.UUID(i) for i in s.recipient_user_ids]
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    last = db.get(ReportRun, s.last_run_id) if s.last_run_id else None
    return ScheduleRead(
        id=s.id, name=s.name, report_key=s.report_key,
        report_name=report.name if report else s.report_key, format=s.format, params=s.params,
        frequency=s.frequency, weekday=s.weekday, day_of_month=s.day_of_month, hour=s.hour,
        timezone=_tz(db, s.organisation_id)[1],
        recipients=[Recipient(id=u.id, name=u.full_name, email=u.email)
                    for i in ids if (u := users.get(i))],
        owner=PersonRef(id=s.owner.id, name=s.owner.full_name) if s.owner else None,
        is_active=s.is_active, paused_reason=s.paused_reason, next_run_at=s.next_run_at,
        last_run_at=s.last_run_at, last_run=read_run(last) if last else None,
        created_at=s.created_at)


def describe(s: ReportSchedule) -> str:
    when = (f"every {WEEKDAYS[s.weekday]}" if s.frequency == ReportFrequency.WEEKLY
            else f"on day {s.day_of_month} of every month")
    return f"{when} at {s.hour:02d}:00"


def _apply(db: Session, actor: Actor, permissions: frozenset[str], s: ReportSchedule,
           data: ScheduleInput) -> None:
    report = _report(data.report_key, permissions)
    today = _today(db, actor.organisation_id)
    _, _, stored = _context(db, actor, permissions, report, data.params, today, scheduled=True)
    _check_recipients(db, actor.organisation_id, report, data.recipient_user_ids)
    taken = db.scalar(select(ReportSchedule.id).where(
        ReportSchedule.organisation_id == actor.organisation_id,
        ReportSchedule.name == data.name, ReportSchedule.id != s.id))
    if taken:
        raise ConflictError(f"A schedule called {data.name!r} already exists")
    s.name, s.report_key, s.format, s.params = data.name, report.key, data.format, stored
    s.frequency, s.weekday, s.day_of_month = data.frequency, data.weekday, data.day_of_month
    s.hour, s.recipient_user_ids = data.hour, [str(i) for i in data.recipient_user_ids]
    s.owner = db.get(User, actor.id)  # whoever last changed it answers for it
    s.is_active = data.is_active
    s.paused_reason = None
    s.lease_until = None
    s.next_run_at = (next_occurrence(s, _tz(db, actor.organisation_id)[0], _now())
                     if data.is_active else None)


def _snapshot(s: ReportSchedule) -> dict:
    return {"name": s.name, "report": s.report_key, "format": s.format.value,
            "params": s.params, "when": describe(s), "recipients": s.recipient_user_ids,
            "active": s.is_active}


def create_schedule(db: Session, actor: Actor, permissions: frozenset[str],
                    data: ScheduleInput) -> ReportSchedule:
    _person(actor, "Scheduling a report")
    s = ReportSchedule(id=uuid.uuid4(), organisation_id=actor.organisation_id)
    _apply(db, actor, permissions, s, data)
    db.add(s)
    db.flush()
    audit.record(db, actor, action="reports.schedule_created", category="reports",
                 summary=f"Scheduled the report {s.name!r} ({describe(s)})",
                 entity_type="report_schedule", entity_id=s.id, details=_snapshot(s))
    db.commit()
    return s


def update_schedule(db: Session, actor: Actor, permissions: frozenset[str],
                    schedule_id: uuid.UUID, data: ScheduleInput) -> ReportSchedule:
    _person(actor, "Changing a report schedule")
    s = _visible_schedule(db, permissions, schedule_id, lock=True)
    before = _snapshot(s)
    _apply(db, actor, permissions, s, data)
    audit.record(db, actor, action="reports.schedule_updated", category="reports",
                 summary=f"Changed the report schedule {s.name!r}",
                 entity_type="report_schedule", entity_id=s.id,
                 details={"before": before, "after": _snapshot(s)})
    db.commit()
    return s


def delete_schedule(db: Session, actor: Actor, permissions: frozenset[str],
                    schedule_id: uuid.UUID) -> None:
    _person(actor, "Deleting a report schedule")
    s = _visible_schedule(db, permissions, schedule_id, lock=True)
    audit.record(db, actor, action="reports.schedule_deleted", category="reports",
                 summary=f"Deleted the report schedule {s.name!r}",
                 entity_type="report_schedule", entity_id=s.id, details=_snapshot(s))
    db.delete(s)
    db.commit()


# --- The worker ----------------------------------------------------------------------------

def claim(now: datetime, limit: int = 5) -> list[tuple[uuid.UUID, uuid.UUID, datetime]]:
    """Lease due schedules to this worker. A run whose worker died is picked up again when
    the lease expires; a slot that already produced a run isn't run twice."""
    with system_session() as db:
        rows = db.execute(text("""
            UPDATE report_schedules SET lease_until = :lease
            WHERE id IN (
                SELECT id FROM report_schedules
                WHERE is_active AND next_run_at <= :now
                  AND (lease_until IS NULL OR lease_until < :now)
                ORDER BY next_run_at
                LIMIT :limit
                FOR UPDATE SKIP LOCKED)
            RETURNING id, organisation_id, next_run_at
        """), {"now": now, "lease": now + LEASE, "limit": limit}).all()
        db.commit()
    return [(r[0], r[1], r[2]) for r in rows]


def _system(org_id: uuid.UUID, s: ReportSchedule) -> Actor:
    return Actor.system(org_id, f"Scheduled report: {s.name}"[:200])


def _pause(db: Session, s: ReportSchedule, reason: str) -> None:
    s.is_active, s.paused_reason, s.next_run_at, s.lease_until = False, reason, None, None
    audit.record(db, _system(s.organisation_id, s), action="reports.schedule_paused",
                 category="reports", summary=f"Paused the report schedule {s.name!r}: {reason}",
                 entity_type="report_schedule", entity_id=s.id, details={"reason": reason})
    if s.owner and s.owner.is_active:
        notifications.notify(
            db, organisation_id=s.organisation_id, user_id=s.owner.id, category="reports",
            title=f"Report schedule paused: {s.name}", body=reason,
            link="/reports?tab=schedules", severity=NotificationSeverity.WARNING, email=True)


def run_schedule(org_id: uuid.UUID, schedule_id: uuid.UUID, slot: datetime,
                 now: datetime) -> str:
    """Run one claimed schedule. Returns what happened, for the worker's count."""
    db = SessionLocal()
    db.info["org_id"] = org_id
    try:
        s = db.scalar(select(ReportSchedule).where(ReportSchedule.id == schedule_id)
                      .with_for_update(of=ReportSchedule))
        if s is None or not s.is_active or s.next_run_at != slot:
            if s is not None:
                s.lease_until = None
                db.commit()
            return "skipped"  # changed since it was claimed
        report = cat.REPORTS.get(s.report_key)
        owner = s.owner
        if report is None:
            _pause(db, s, "This report is no longer offered")
            db.commit()
            return "paused"
        if owner is None or not owner.is_active:
            _pause(db, s, "Its owner's account is no longer active. Whoever changes the "
                          "schedule next becomes its owner.")
            db.commit()
            return "paused"
        if not _eligible(owner, report):
            _pause(db, s, f"{owner.full_name} can no longer run the {report.name.lower()} "
                          "report. Whoever changes the schedule next becomes its owner.")
            db.commit()
            return "paused"
        tz = _tz(db, org_id)[0]
        permissions = frozenset(owner.permission_codes)
        as_owner = Actor(ActorType.USER, owner.id, owner.full_name, org_id)
        system = _system(org_id, s)
        outcome = "succeeded"
        try:
            ctx, title, stored = _context(db, as_owner, permissions, report,
                                          ReportParams(**s.params), slot.astimezone(tz).date(),
                                          scheduled=True)
            with db.begin_nested():
                row = _produce(db, system, report, ctx, title, stored, s.format,
                               requested_by=None, schedule=s, scheduled_for=slot)
        except IntegrityError:
            # This slot already produced a run (an earlier worker died after it): move on.
            row, outcome = None, "duplicate"
        except Exception as exc:  # noqa: BLE001 - recorded on a failed run, the owner is told
            log.exception("scheduled report failed", extra={"schedule": str(s.id)})
            outcome = "failed"
            message = (str(exc) if isinstance(exc, BusinessRuleError | NotFoundError) else
                       f"Something went wrong producing the report ({type(exc).__name__}).")
            row = ReportRun(
                id=uuid.uuid4(), organisation_id=org_id, report_key=report.key,
                title=s.name[:200], params=s.params, format=s.format,
                status=ReportRunStatus.FAILED, schedule_id=s.id, scheduled_for=slot,
                error=message[:1000], created_at=_now(), delivered_to=[])
            db.add(row)
            db.flush()
            notifications.notify(
                db, organisation_id=org_id, user_id=owner.id, category="reports",
                title=f"Scheduled report failed: {s.name}", body=message[:1000],
                link=f"/reports?tab=history&run={row.id}",
                severity=NotificationSeverity.WARNING, email=True)
        if row is not None and outcome == "succeeded":
            _deliver(db, s, report, row, system)
        s.last_run_at = now
        if row is not None:
            s.last_run_id = row.id
        s.next_run_at = next_occurrence(s, tz, max(slot, now))
        s.lease_until = None
        db.commit()
        metrics.REPORT_RUNS.labels("schedule", outcome).inc()
        return outcome
    finally:
        db.close()


def _deliver(db: Session, s: ReportSchedule, report: cat.Report, row: ReportRun,
             system: Actor) -> None:
    ids = [uuid.UUID(i) for i in s.recipient_user_ids]
    users = list(db.scalars(select(User).where(User.organisation_id == s.organisation_id,
                                               User.id.in_(ids)))) if ids else []
    sent, skipped = [], []
    period = (f"{row.period_start:%d %b %Y} to {row.period_end:%d %b %Y}"
              if row.period_start else f"as of {row.created_at:%d %b %Y}")
    for u in users:
        if not _eligible(u, report):
            skipped.append(u.full_name)
            continue
        notifications.notify(
            db, organisation_id=s.organisation_id, user_id=u.id, category="reports",
            title=f"Report ready: {s.name}",
            body=(f"{row.title}, {period}: {row.row_count} rows. Download it in RayHR within "
                  f"{RETENTION_DAYS} days."),
            link=f"/reports?tab=history&run={row.id}", severity=NotificationSeverity.INFO,
            email=True)
        sent.append(u.full_name)
    row.delivered_to = sent
    if skipped:
        audit.record(db, system, action="reports.recipients_skipped", category="reports",
                     summary=f"Didn't send {s.name!r} to {', '.join(skipped)}: they can no "
                             "longer run this report",
                     entity_type="report_run", entity_id=row.id, details={"skipped": skipped})


def run_due(now: datetime) -> int:
    claimed = claim(now)
    for schedule_id, org_id, slot in claimed:
        try:
            run_schedule(org_id, schedule_id, slot, now)
        except Exception:  # noqa: BLE001 - the lease expires and it's tried again
            log.exception("report schedule crashed", extra={"schedule": str(schedule_id)})
    return len(claimed)
