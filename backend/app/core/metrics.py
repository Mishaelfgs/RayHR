"""Prometheus metrics.

What is measured, and what isn't:

- Requests by method, route *template* and status, and their duration. Templates
  (``/api/v1/employees/{employee_id}``), never raw paths, so no IDs or names end up in
  labels and the number of series stays bounded.
- Sign-ins, refusals by rate limit and AI runs, by outcome.
- Work waiting in the database (workflow runs, emails, scheduled jobs, approvals) and
  whether the automation worker is alive, read when Prometheus scrapes.

Counts are totals across organisations: no organisation or person appears in any label,
so the monitoring system holds no tenant data.

Each API process keeps its own counters; run one process per container (the default) and
let Prometheus add them up.
"""

import logging
import threading
import time
from datetime import UTC, datetime, timedelta

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    disable_created_metrics,
    generate_latest,
)
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector

log = logging.getLogger("rayhr.metrics")

disable_created_metrics()  # no *_created series: timestamps nobody alerts on
REGISTRY = CollectorRegistry(auto_describe=True)

HTTP_REQUESTS = Counter(
    "rayhr_http_requests", "API requests handled", ["method", "route", "status"],
    registry=REGISTRY)
HTTP_DURATION = Histogram(
    "rayhr_http_request_duration_seconds", "Time to handle an API request", ["method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30), registry=REGISTRY)
HTTP_IN_PROGRESS = Gauge(
    "rayhr_http_requests_in_progress", "API requests being handled now", registry=REGISTRY)
SIGN_INS = Counter(
    "rayhr_sign_ins", "Sign-in attempts by method and outcome", ["method", "outcome"],
    registry=REGISTRY)
RATE_LIMITED = Counter(
    "rayhr_rate_limited", "Requests refused by a rate limit", ["limiter"], registry=REGISTRY)
AI_RUNS = Counter(
    "rayhr_ai_runs", "AI assistant runs, screening summaries and briefings by outcome",
    ["kind", "outcome"], registry=REGISTRY)
AI_TOKENS = Counter(
    "rayhr_ai_tokens", "Tokens used by AI runs", ["direction"], registry=REGISTRY)
REPORT_RUNS = Counter(
    "rayhr_report_runs", "Reports produced, by how they started and their outcome",
    ["trigger", "outcome"], registry=REGISTRY)

# The worker is considered alive if it finished a pass this recently.
WORKER_ALIVE_SECONDS = 120
# Queued runs and emails this far past due mean nothing is picking them up.
OVERDUE = timedelta(minutes=5)


class WorkloadCollector(Collector):
    """Reads queue depths and worker heartbeats from the database at scrape time.

    Results are cached briefly so frequent scrapes (or several scrapers) don't add load,
    and a slow or failing database turns into ``rayhr_metrics_database_up 0`` instead of a
    failed scrape."""

    cache_seconds = 10.0

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._at = 0.0
        self._families: list[GaugeMetricFamily] = []

    def describe(self):  # noqa: ANN201 - no fixed description; read at scrape time
        return []

    def collect(self):  # noqa: ANN201
        with self._lock:
            if time.monotonic() - self._at > self.cache_seconds:
                self._families = self._read()
                self._at = time.monotonic()
            yield from self._families

    def reset(self) -> None:
        with self._lock:
            self._at = 0.0

    def _read(self) -> list[GaugeMetricFamily]:
        up = GaugeMetricFamily("rayhr_metrics_database_up",
                               "1 if the workload metrics could be read from the database")
        try:
            families = _workload()
        except Exception as exc:  # noqa: BLE001 - report it as a metric, keep serving
            log.warning("workload metrics unavailable: %s", exc.__class__.__name__)
            up.add_metric([], 0)
            return [up]
        up.add_metric([], 1)
        return [up, *families]


def _gauge(name: str, doc: str, value: float | None = None,
           labels: list[str] | None = None) -> GaugeMetricFamily:
    g = GaugeMetricFamily(name, doc, labels=labels)
    if value is not None:
        g.add_metric([], value)
    return g


def _workload() -> list[GaugeMetricFamily]:
    from sqlalchemy import func, select, text

    from app.database.session import engine, system_session
    from app.models import (
        Approval,
        BackupRun,
        EmailMessage,
        ScheduledJobRun,
        WorkerHeartbeat,
        WorkflowRun,
    )
    from app.models.enums import ApprovalStatus, EmailStatus, JobRunStatus, WorkflowRunStatus

    now = datetime.now(UTC)
    out: list[GaugeMetricFamily] = []
    with system_session() as db:
        db.execute(text("SET LOCAL statement_timeout = '3s'"))

        active = (WorkflowRunStatus.QUEUED, WorkflowRunStatus.RUNNING, WorkflowRunStatus.WAITING)
        runs = _gauge("rayhr_workflow_runs", "Workflow runs not yet finished, by status",
                      labels=["status"])
        counts = dict(db.execute(select(WorkflowRun.status, func.count())
                                 .where(WorkflowRun.status.in_(active))
                                 .group_by(WorkflowRun.status)).all())
        for status in active:
            runs.add_metric([status.value], counts.get(status, 0))
        out.append(runs)
        out.append(_gauge(
            "rayhr_workflow_runs_overdue", "Queued workflow runs more than 5 minutes past due",
            db.scalar(select(func.count()).where(WorkflowRun.status == WorkflowRunStatus.QUEUED,
                                                 WorkflowRun.next_attempt_at < now - OVERDUE))))

        emails = _gauge("rayhr_emails_pending", "Emails waiting to be sent, by status",
                        labels=["status"])
        pending = (EmailStatus.QUEUED, EmailStatus.SENDING)
        counts = dict(db.execute(select(EmailMessage.status, func.count())
                                 .where(EmailMessage.status.in_(pending))
                                 .group_by(EmailMessage.status)).all())
        for status in pending:
            emails.add_metric([status.value], counts.get(status, 0))
        out.append(emails)
        oldest = db.scalar(select(func.min(EmailMessage.created_at))
                           .where(EmailMessage.status == EmailStatus.QUEUED))
        out.append(_gauge("rayhr_email_oldest_queued_seconds",
                          "Age of the oldest email still queued (0 when none)",
                          max(0.0, (now - oldest).total_seconds()) if oldest else 0))
        out.append(_gauge(
            "rayhr_emails_failed_last_day", "Emails that failed for good in the last 24 hours",
            db.scalar(select(func.count()).where(EmailMessage.status == EmailStatus.FAILED,
                                                 EmailMessage.created_at > now - timedelta(1)))))
        out.append(_gauge(
            "rayhr_job_runs_failed_last_day",
            "Scheduled HR job runs that failed in the last 24 hours",
            db.scalar(select(func.count()).where(ScheduledJobRun.status == JobRunStatus.FAILED,
                                                 ScheduledJobRun.started_at
                                                 > now - timedelta(1)))))
        out.append(_gauge(
            "rayhr_approvals_pending", "Approval requests waiting for a decision",
            db.scalar(select(func.count()).where(Approval.status == ApprovalStatus.PENDING))))

        beats = db.execute(select(WorkerHeartbeat.last_pass_at)
                           .where(WorkerHeartbeat.stopped_at.is_(None))).scalars().all()
        ages = [(now - b).total_seconds() for b in beats if b is not None]
        out.append(_gauge("rayhr_workers_alive",
                          f"Automation workers that finished a pass in the last "
                          f"{WORKER_ALIVE_SECONDS} seconds",
                          sum(1 for a in ages if a <= WORKER_ALIVE_SECONDS)))
        last = GaugeMetricFamily("rayhr_worker_last_pass_age_seconds",
                                 "Seconds since any automation worker finished a pass "
                                 "(absent if none has ever run)")
        if ages:
            last.add_metric([], max(0.0, min(ages)))
        out.append(last)

        def last(kind: str):  # noqa: ANN202
            return db.execute(select(BackupRun.finished_at, BackupRun.size_bytes)
                              .where(BackupRun.kind == kind, BackupRun.status == "succeeded")
                              .order_by(BackupRun.finished_at.desc()).limit(1)).first()

        backup, verify = last("backup"), last("verify")
        out.append(_gauge("rayhr_backup_last_success_timestamp_seconds",
                          "When the last backup finished (Unix time; 0 if none has)",
                          backup[0].timestamp() if backup else 0))
        out.append(_gauge("rayhr_backup_last_size_bytes", "Size of the last backup file",
                          (backup[1] or 0) if backup else 0))
        out.append(_gauge("rayhr_backup_last_verified_timestamp_seconds",
                          "When a backup was last restored and checked (Unix time; 0 if never)",
                          verify[0].timestamp() if verify else 0))
        out.append(_gauge(
            "rayhr_backups_failed_last_day", "Backup or restore-check runs that failed in 24 h",
            db.scalar(select(func.count()).where(BackupRun.status == "failed",
                                                 BackupRun.started_at > now - timedelta(1)))))

    pool = engine.pool
    out.append(_gauge("rayhr_db_pool_connections_in_use",
                      "Database connections checked out by this API process",
                      getattr(pool, "checkedout", lambda: 0)()))
    return out


workload = WorkloadCollector()
REGISTRY.register(workload)


def _register_process_collectors() -> None:
    from prometheus_client import GCCollector, PlatformCollector, ProcessCollector

    for c in (ProcessCollector, PlatformCollector, GCCollector):
        try:
            c(registry=REGISTRY)
        except ValueError:  # already registered (module reloaded in tests)
            pass


_register_process_collectors()


def render() -> tuple[bytes, str]:
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
