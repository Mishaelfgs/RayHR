"""Worker heartbeats: each worker process records every pass, so monitoring can tell a
stalled or stopped worker from an idle one (``rayhr_workers_alive``)."""

import logging
import os
import socket
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_, update

from app.database.session import system_session
from app.models import WorkerHeartbeat

log = logging.getLogger("rayhr.automation.heartbeat")
KEEP = timedelta(days=7)


def _now() -> datetime:
    return datetime.now(UTC)


class Heartbeat:
    def __init__(self) -> None:
        self.id = uuid.uuid4()
        self._ok = False
        try:
            with system_session() as db:
                cutoff = _now() - KEEP
                db.execute(delete(WorkerHeartbeat).where(or_(
                    WorkerHeartbeat.stopped_at < cutoff,
                    WorkerHeartbeat.last_pass_at < cutoff,
                    (WorkerHeartbeat.last_pass_at.is_(None))
                    & (WorkerHeartbeat.started_at < cutoff))))
                db.add(WorkerHeartbeat(id=self.id, hostname=socket.gethostname()[:255],
                                       pid=os.getpid(), started_at=_now(), passes=0,
                                       failed_passes=0, last_result={}))
                db.commit()
            self._ok = True
        except Exception:  # noqa: BLE001 - monitoring must never stop the worker
            log.exception("couldn't record the worker heartbeat")

    def beat(self, result: dict[str, int] | None) -> None:
        """Record a finished pass; ``None`` means the pass failed."""
        if not self._ok:
            return
        values: dict = {"last_pass_at": _now(), "passes": WorkerHeartbeat.passes + 1}
        if result is None:
            values |= {"failed_passes": WorkerHeartbeat.failed_passes + 1,
                       "last_error_at": _now()}
        else:
            values["last_result"] = result
        self._update(values)

    def stop(self) -> None:
        if self._ok:
            self._update({"stopped_at": _now()})

    def _update(self, values: dict) -> None:
        try:
            with system_session() as db:
                db.execute(update(WorkerHeartbeat).where(WorkerHeartbeat.id == self.id)
                           .values(**values))
                db.commit()
        except Exception:  # noqa: BLE001
            log.warning("couldn't update the worker heartbeat", exc_info=True)
