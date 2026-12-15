"""Structured JSON logging (no secrets, no raw bodies)."""

from __future__ import annotations

import json
import sys
import time
from typing import Any


def log(level: str, event: str, **fields: Any) -> None:
    record = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "level": level,
        "event": event,
    }
    for key, value in fields.items():
        if key.lower() in {"key", "token", "secret", "authorization", "password"}:
            value = "***REDACTED***"
        record[key] = value
    print(
        json.dumps(record, ensure_ascii=False, sort_keys=True),
        file=sys.stderr,
        flush=True,
    )


def info(event: str, **fields: Any) -> None:
    log("INFO", event, **fields)


def warn(event: str, **fields: Any) -> None:
    log("WARN", event, **fields)


def error(event: str, **fields: Any) -> None:
    log("ERROR", event, **fields)
