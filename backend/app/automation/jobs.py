"""Built-in scheduled HR jobs, run by the automation worker.

Each job runs once per organisation per period (a day, a month or a year) in the
organisation's own time zone. A row in `scheduled_job_runs` claims the period, so with
several workers a period still runs once; a run whose worker died is picked up again when
its lease expires, which is safe because every job is idempotent. Jobs work only through
the same domain services people use, under the organisation's RLS context, and every
change they make is audited under a system actor.

Leave accrual needs no job: balances are computed from rules on demand (see
app.services.leave), so a "monthly" type's balance grows by itself.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.database.session import SessionLocal, system_session
from app.models import Organisation, ScheduledJobRun
from app.models.enums import ActorType, JobRunStatus, NotificationSeverity
from app.services import notifications
from app.services.audit import Actor

log = logging.getLogger("rayhr.automation.jobs")

MAX_ATTEMPTS = 5
BACKOFF = [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15),
           timedelta(minutes=60)]
LEASE = timedelta(minutes=10)
CHECK_EVERY = timedelta(seconds=60)


@dataclass(frozen=True)
class Job:
    key: str
    label: str
    description: str
    cadence: str
    period: Callable[[date], str]  # the period that is due on a local date
    run: Callable[[Session, Actor, date], tuple[str, dict]]


def _run_terminations(db: Session, actor: Actor, today: date) -> tuple[str, dict]:
    from app.services.lifecycle import due_terminations, finalise_termination
    ended = []
    for emp in due_terminations(db, actor.organisation_id, today):
        finalise_termination(db, actor, emp, emp.termination_date,
                             "Employment ended after the scheduled last day")
        ended.append(emp.full_name)
    db.commit()
    if not ended:
        return "No employment ended today", {"ended": 0}
    return f"Employment ended for {', '.join(ended[:5])}" + (
        f" and {len(ended) - 5} more" if len(ended) > 5 else ""), {"ended": len(ended)}


def _run_carry_over(db: Session, actor: Actor, today: date) -> tuple[str, dict]:
    from app.services.leave import carry_over
    result = carry_over(db, actor, today.year - 1)
    if not result["carried_days"]:
        what = "no leave type carries days over" if not result["types"] else \
            "nobody had unused days to carry"
        return f"Nothing carried from {today.year - 1}: {what}", result
    return f"Carried {today.year - 1} leave into {today.year}: " + ", ".join(
        f"{k} {v:g} days for {result['adjustments']} balance(s)"
        for k, v in result["carried_days"].items()), result


def _run_carry_over_expiry(db: Session, actor: Actor, today: date) -> tuple[str, dict]:
    from app.services.leave import expire_carry_over
    # On the first of a month, deadlines at the end of the previous month have passed.
    first = today.replace(day=1)
    last_month = first - timedelta(days=1)
    result = expire_carry_over(db, actor, last_month.year, last_month.month)
    if not result["expired_days"]:
        return f"No carried-over days expired at the end of {last_month:%B %Y}", result
    return f"Expired carried-over days not used by {last_month:%d %B %Y}: " + ", ".join(
        f"{k} {v:g} days" for k, v in result["expired_days"].items()), result


def _run_report_retention(db: Session, actor: Actor, today: date) -> tuple[str, dict]:
    from app.services.reports import RETENTION_DAYS, expire
    deleted = expire(db, actor.organisation_id, datetime.now(UTC))
    db.commit()
    if not deleted:
        return "No report files had reached their deletion date", {"deleted": 0}
    return (f"Deleted the files of {deleted} report run(s) older than {RETENTION_DAYS} days",
            {"deleted": deleted})


def _run_policy_versions(db: Session, actor: Actor, today: date) -> tuple[str, dict]:
    from app.services.knowledge import note_versions
    noted = note_versions(db, actor, today)
    db.commit()
    if not noted:
        return "No new policy version took effect", {"versions": 0}
    unreadable = sum(not n["searchable"] for n in noted)
    names = ", ".join(f"{n['version']} ({n['policy']})" for n in noted[:5])
    more = f" and {len(noted) - 5} more" if len(noted) > 5 else ""
    tail = f"; {unreadable} can't be searched yet, HR was warned" if unreadable else ""
    return f"Now in effect: {names}{more}{tail}", {"versions": len(noted),
                                                   "not_searchable": unreadable}


JOBS: dict[str, Job] = {j.key: j for j in [
    Job("terminations", "End employment after the last day",
        "Ends employment for people whose scheduled last day has passed: their status "
        "changes, their account is switched off and later leave is withdrawn.",
        "Every day, just after midnight", lambda d: d.isoformat(), _run_terminations),
    Job("leave_carry_over", "Carry over unused leave",
        "Moves unused days of last year into this year, up to each leave type's limit.",
        "Every year on 1 January", lambda d: str(d.year), _run_carry_over),
    Job("leave_carry_over_expiry", "Expire unused carried-over leave",
        "Removes carried-over days not used by a leave type's deadline.",
        "On the 1st of every month", lambda d: f"{d:%Y-%m}", _run_carry_over_expiry),
    Job("report_retention", "Delete expired report files",
        "Deletes the files of report runs older than 30 days. The run stays in the history, "
        "marked as expired.",
        "Every day, just after midnight", lambda d: d.isoformat(), _run_report_retention),
    Job("policy_versions", "Bring in new policy versions",
        "Records each policy version on the day it takes effect and tells HR, warning when "
        "it can't be read. Search uses the version in effect from midnight either way.",
        "Every day, just after midnight", lambda d: d.isoformat(), _run_policy_versions),
]}


def job_actor(org_id: uuid.UUID, job: Job) -> Actor:
    return Actor(ActorType.SYSTEM, None, f"Scheduled job: {job.label}", org_id)


def local_today(now: datetime, tz_name: str) -> date:
    try:
        tz = ZoneInfo(tz_name or "UTC")
    except Exception:  # noqa: BLE001 - an unknown zone must not stop the jobs
        tz = ZoneInfo("UTC")
    return now.astimezone(tz).date()


def _claim(org_id: uuid.UUID, key: str, period: str, now: datetime) -> int | None:
    """Claim a period for this worker. Returns the attempt number, or None if the period
    already ran, is running elsewhere, or is waiting to be retried."""
    with system_session() as db:
        row = db.execute(text("""
            INSERT INTO scheduled_job_runs
                (id, organisation_id, job_key, period, status, attempts, started_at,
                 lease_until, details)
            VALUES (:id, :org, :key, :period, 'running', 1, :now, :lease, '{}'::jsonb)
            ON CONFLICT (organisation_id, job_key, period) DO UPDATE
               SET status = 'running', attempts = scheduled_job_runs.attempts + 1,
                   started_at = :now, lease_until = :lease, finished_at = NULL,
                   next_attempt_at = NULL
             WHERE (scheduled_job_runs.status = 'failed'
                    AND scheduled_job_runs.next_attempt_at <= :now)
                OR (scheduled_job_runs.status = 'running'
                    AND scheduled_job_runs.lease_until < :now)
            RETURNING attempts
        """), {"id": uuid.uuid4(), "org": org_id, "key": key, "period": period, "now": now,
               "lease": now + LEASE}).first()
        db.commit()
    return row[0] if row else None


def _finish(org_id: uuid.UUID, key: str, period: str, **values) -> None:
    with system_session() as db:
        run = db.scalar(select(ScheduledJobRun).where(
            ScheduledJobRun.organisation_id == org_id, ScheduledJobRun.job_key == key,
            ScheduledJobRun.period == period))
        for k, v in values.items():
            setattr(run, k, v)
        run.lease_until = None
        run.finished_at = datetime.now(run.started_at.tzinfo)
        db.commit()


def _alert(org_id: uuid.UUID, job: Job, error: str) -> None:
    from app.automation.engine import _users_with_role
    with system_session() as db:
        for u in _users_with_role(db, org_id, "hr_manager"):
            notifications.notify(
                db, organisation_id=org_id, user_id=u.id, category="workflow",
                title=f"Scheduled job failed: {job.label}", body=error[:1000],
                link="/automation?tab=jobs", severity=NotificationSeverity.WARNING, email=True)
        db.commit()


def run_job(org_id: uuid.UUID, job: Job, period: str, today: date, now: datetime) -> bool:
    """Run one job for one organisation if its period is free. Returns True if it ran."""
    attempt = _claim(org_id, job.key, period, now)
    if attempt is None:
        return False
    db = SessionLocal()
    db.info["org_id"] = org_id  # the job runs under the tenant's RLS context
    try:
        summary, details = job.run(db, job_actor(org_id, job), today)
    except Exception as exc:  # noqa: BLE001 - recorded, retried and alerted below
        db.rollback()
        log.exception("scheduled job failed", extra={"job": job.key, "org": str(org_id)})
        error = f"{exc.__class__.__name__}: {exc}"[:2000]
        final = attempt >= MAX_ATTEMPTS
        _finish(org_id, job.key, period, status=JobRunStatus.FAILED, error=error,
                next_attempt_at=None if final else
                now + BACKOFF[min(attempt - 1, len(BACKOFF) - 1)])
        if final:
            _alert(org_id, job, error)
        return True
    finally:
        db.close()
    _finish(org_id, job.key, period, status=JobRunStatus.SUCCEEDED, summary=summary[:2000],
            details=details, error=None)
    return True


def period_date(period: str) -> date:
    """The local date a period stands for: the day itself, or the first of the month/year."""
    if len(period) == 4:
        return date(int(period), 1, 1)
    if len(period) == 7:
        return date(int(period[:4]), int(period[5:]), 1)
    return date.fromisoformat(period)


_last_check: datetime | None = None


def run_due(now: datetime, force: bool = False) -> int:
    """Run every job whose current period hasn't run, for every organisation. Checked at
    most once a minute unless forced."""
    global _last_check
    if not force and _last_check and now - _last_check < CHECK_EVERY:
        return 0
    _last_check = now
    with system_session() as db:
        orgs = db.execute(select(Organisation.id, Organisation.timezone)).all()
        done = {(r.organisation_id, r.job_key, r.period) for r in db.execute(
            select(ScheduledJobRun.organisation_id, ScheduledJobRun.job_key,
                   ScheduledJobRun.period)
            .where(ScheduledJobRun.status == JobRunStatus.SUCCEEDED,
                   ScheduledJobRun.started_at >= now - timedelta(days=400)))}
        # Failed runs of earlier periods whose retry is due (the current period's are
        # retried by the loop below).
        retries = db.execute(select(ScheduledJobRun.organisation_id, ScheduledJobRun.job_key,
                                    ScheduledJobRun.period).where(
            ScheduledJobRun.status == JobRunStatus.FAILED,
            ScheduledJobRun.next_attempt_at <= now)).all()
    ran = 0
    for org_id, key, period in retries:
        job = JOBS.get(key)
        if job:
            try:
                ran += run_job(org_id, job, period, period_date(period), now)
            except Exception:  # noqa: BLE001
                log.exception("scheduled job crashed", extra={"job": key})
    for org_id, tz_name in orgs:
        today = local_today(now, tz_name)
        for job in JOBS.values():
            period = job.period(today)
            if (org_id, job.key, period) in done:
                continue
            try:
                ran += run_job(org_id, job, period, today, now)
            except Exception:  # noqa: BLE001 - one organisation must not stop the others
                log.exception("scheduled job crashed", extra={"job": job.key})
    return ran

