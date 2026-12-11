"""Structured (JSON) application logging.

Every line is one JSON object: time, level, logger and message, any fields passed with
``extra=`` (request id, route, status, duration, organisation and user ids, worker
counts), and the trace and span ids when tracing is on.
"""

import json
import logging
import sys
from datetime import UTC, datetime

from app.core.tracing import current_ids

# Attributes every LogRecord has; anything else came from ``extra=``.
_STANDARD = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime",
                                                                          "taskName"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, value in vars(record).items():
            if key not in _STANDARD and not key.startswith("_") and key not in payload:
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


_base_factory = logging.getLogRecordFactory()


def _record_with_trace(*args, **kwargs) -> logging.LogRecord:
    """Stamp each record with the active trace when it is created, so the ids are right
    even if a handler formats it later."""
    record = _base_factory(*args, **kwargs)
    ids = current_ids()
    if ids:
        record.trace_id, record.span_id = ids
    return record


def configure_logging(level: str = "INFO") -> None:
    logging.setLogRecordFactory(_record_with_trace)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    logging.getLogger("uvicorn.access").handlers = []
    logging.getLogger("uvicorn.access").propagate = False
