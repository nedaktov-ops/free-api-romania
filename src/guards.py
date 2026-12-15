"""Safety guards: pipeline mode, dry-run and free-tier request quota."""

from __future__ import annotations

from . import config
from .logging_utils import warn


class QuotaExceeded(RuntimeError):
    pass


class QuotaGuard:
    def __init__(self, max_requests: int | None = None):
        if max_requests is None:
            max_requests = config.int_env("MAX_REQUESTS_PER_RUN", 200)
        self.max_requests = max_requests
        self.used = 0

    def allow(self, n: int = 1) -> bool:
        if self.used + n > self.max_requests:
            warn("quota_exceeded", used=self.used, requested=n, limit=self.max_requests)
            raise QuotaExceeded(
                f"request quota {self.max_requests} exceeded (used {self.used}, +{n})"
            )
        self.used += n
        return True


def assert_writer_allowed(mode: str) -> None:
    config.require_writable(mode)
