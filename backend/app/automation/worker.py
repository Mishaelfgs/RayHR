"""The automation worker: ``python -m app.automation.worker`` (``--once`` for one pass).

Runs alongside the API. Several workers can run at once; runs are leased, so each step
executes on one worker only. Stop with Ctrl-C or SIGTERM; the current pass finishes first.

Policy library documents are read on a thread of their own, because text recognition can
spend minutes on a scan, and workflows, approvals and emails shouldn't wait for it.
"""

import argparse
import logging
import signal
import threading
import time

import app.services.automation  # noqa: F401 - registers the approval handler
from app.automation.engine import now_utc as engine_now
from app.automation.engine import tick
from app.automation.heartbeat import Heartbeat
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.tracing import configure_tracing, tracer
from app.services import knowledge

log = logging.getLogger("rayhr.automation.worker")


class DocumentReader(threading.Thread):
    """Reads policy library documents, one lease at a time, until stopped."""

    def __init__(self, interval: float) -> None:
        super().__init__(name="policy-library-reader", daemon=True)
        self.interval = interval
        self.stopping = threading.Event()

    def run(self) -> None:
        while not self.stopping.is_set():
            with tracer.start_as_current_span("worker.knowledge"):
                try:
                    done = knowledge.index_due(engine_now())
                except Exception:  # noqa: BLE001 - keep reading; leases make it safe to retry
                    log.exception("reading policy library documents failed")
                    done = 0
            if done:
                log.info("policy library documents read", extra={"knowledge": done})
            else:
                self.stopping.wait(self.interval)


def main() -> None:
    parser = argparse.ArgumentParser(description="RayHR automation worker")
    parser.add_argument("--once", action="store_true", help="run one pass and exit")
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level)
    configure_tracing("rayhr-worker")
    heartbeat = Heartbeat()
    if args.once:
        done = run_pass(heartbeat, read_documents=True)
        heartbeat.stop()
        log.info("worker pass", extra=done or {})
        return
    reader = DocumentReader(settings.worker_poll_seconds)
    reader.start()
    stopping = False

    def stop(*_: object) -> None:
        nonlocal stopping
        stopping = True
        log.info("worker stopping after this pass")

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    interval = settings.worker_poll_seconds
    log.info("automation worker started", extra={"poll_seconds": interval,
                                                 "worker_id": str(heartbeat.id)})
    while not stopping:
        done = run_pass(heartbeat)
        if done and any(done.values()):
            log.info("worker pass", extra=done)
        else:
            time.sleep(interval)
    reader.stopping.set()
    reader.join(timeout=30)  # a document still being read is read again after its lease
    heartbeat.stop()


def run_pass(heartbeat: Heartbeat, *, read_documents: bool = False) -> dict[str, int] | None:
    """One pass, traced and recorded in the heartbeat. ``None`` if it failed. Documents
    are read here only in a single pass (--once); otherwise the reader thread reads them."""
    with tracer.start_as_current_span("worker.pass") as span:
        try:
            done = tick(read_documents=read_documents)
        except Exception:  # noqa: BLE001 - keep the worker alive; the next pass retries
            log.exception("worker pass failed")
            heartbeat.beat(None)
            return None
        span.set_attributes({f"rayhr.{k}": v for k, v in done.items()})
    heartbeat.beat(done)
    return done


if __name__ == "__main__":
    main()
