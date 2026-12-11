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
from app.core.config import get_settings
from app.core.logging import configure_logging

log = logging.getLogger("rayhr.automation.worker")


def main() -> None:
    parser = argparse.ArgumentParser(description="RayHR automation worker")
    parser.add_argument("--once", action="store_true", help="run one pass and exit")
    args = parser.parse_args()
    configure_logging()
    if args.once:
        log.info("worker pass", extra=tick())
        return
    stopping = False

    def stop(*_: object) -> None:
        nonlocal stopping
        stopping = True
        log.info("worker stopping after this pass")

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    interval = get_settings().worker_poll_seconds
    log.info("automation worker started", extra={"poll_seconds": interval})
    while not stopping:
        try:
            done = tick()
        except Exception:  # noqa: BLE001 - keep the worker alive; the next pass retries
            log.exception("worker pass failed")
            done = {}
        if not any(done.values()):
            time.sleep(interval)


if __name__ == "__main__":
    main()
