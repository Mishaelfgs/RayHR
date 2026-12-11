"""The automation worker: ``python -m app.automation.worker`` (``--once`` for one pass).

Runs alongside the API. Several workers can run at once; runs are leased, so each step
executes on one worker only. Stop with Ctrl-C or SIGTERM; the current pass finishes first.
"""

import argparse
import logging
import signal
import time

import app.services.automation  # noqa: F401 - registers the approval handler
from app.automation.engine import tick
from app.automation.heartbeat import Heartbeat
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.tracing import configure_tracing, tracer

log = logging.getLogger("rayhr.automation.worker")


def main() -> None:
    parser = argparse.ArgumentParser(description="RayHR automation worker")
    parser.add_argument("--once", action="store_true", help="run one pass and exit")
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level)
    configure_tracing("rayhr-worker")
    heartbeat = Heartbeat()
    if args.once:
        done = run_pass(heartbeat)
        heartbeat.stop()
        log.info("worker pass", extra=done or {})
        return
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
    heartbeat.stop()


def run_pass(heartbeat: Heartbeat) -> dict[str, int] | None:
    """One pass, traced and recorded in the heartbeat. ``None`` if it failed."""
    with tracer.start_as_current_span("worker.pass") as span:
        try:
            done = tick()
        except Exception:  # noqa: BLE001 - keep the worker alive; the next pass retries
            log.exception("worker pass failed")
            heartbeat.beat(None)
            return None
        span.set_attributes({f"rayhr.{k}": v for k, v in done.items()})
    heartbeat.beat(done)
    return done


if __name__ == "__main__":
    main()
