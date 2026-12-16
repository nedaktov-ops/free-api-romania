"""Polite HTTP client: User-Agent, robots.txt, timeout, backoff + jitter.

Connectors accept any object implementing get_json(url, params=None), so tests can
inject an offline fake and no test needs network access.
"""

from __future__ import annotations

import random
import time
import urllib.robotparser
from typing import Any
from urllib.parse import urljoin, urlparse

import requests

from . import config
from .guards import QuotaGuard
from .logging_utils import info, warn


class RobotsDisallowed(RuntimeError):
    pass


class PoliteClient:
    def __init__(
        self,
        quota: QuotaGuard | None = None,
        politeness: dict[str, Any] | None = None,
        user_agent: str | None = None,
        respect_robots: bool = True,
        session: Any | None = None,
    ) -> None:
        cfg = config.load_yaml("sources")["politeness"]
        self.politeness = politeness or cfg
        self.quota = quota or QuotaGuard()
        self.user_agent = user_agent or config.env(
            "USER_AGENT",
            "FreeApiRomaniaBot/0.1 (+https://github.com/nedaktov-ops/free-api-romania)",
        )
        self.respect_robots = respect_robots
        self.session = session or requests.Session()
        self.session.headers.update(
            {"User-Agent": self.user_agent, "Accept": "application/json"}
        )
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}
        self._crawl_delay: dict[str, float] = {}
        self._last_host_access: dict[str, float] = {}

    def _host(self, url: str) -> str:
        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}"

    def _robots_allowed(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        host = self._host(url)
        if host not in self._robots:
            parser = urllib.robotparser.RobotFileParser()
            robots_url = urljoin(host + "/", "robots.txt")
            try:
                resp = self.session.get(
                    robots_url, timeout=self.politeness["timeout_seconds"]
                )
                parser.parse(resp.text.splitlines())
            except Exception as exc:
                warn("robots_fetch_failed", host=host, error=str(exc), decision="allow")
                return True
            self._robots[host] = parser
            declared = parser.crawl_delay(self.user_agent)
            if declared is None:
                declared = parser.crawl_delay("*")
            if declared is not None:
                self._crawl_delay[host] = float(declared)
        return self._robots[host].can_fetch(self.user_agent, url)

    def _pace(self, url: str) -> None:
        host = self._host(url)
        delay = max(
            float(config.env("POLITE_DELAY_SECONDS", "0.5")),
            self._crawl_delay.get(host, 0.0),
        )
        # Per-host jitter breaks lockstep retries across hosts.
        delay += random.uniform(0, float(self.politeness["backoff_jitter_seconds"]))
        last = self._last_host_access.get(host)
        if last is not None:
            wait = delay - (time.monotonic() - last)
            if wait > 0:
                time.sleep(wait)
        self._last_host_access[host] = time.monotonic()

    def get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        if not self._robots_allowed(url):
            warn("robots_disallowed", url=url)
            raise RobotsDisallowed(f"robots.txt disallows {url}")
        attempts = int(self.politeness["retry_attempts"])
        base = float(self.politeness["backoff_base_seconds"])
        jitter = float(self.politeness["backoff_jitter_seconds"])
        timeout = float(self.politeness["timeout_seconds"])
        last_exc: Exception | None = None
        for attempt in range(attempts):
            self.quota.allow(1)
            self._pace(url)
            try:
                response = self.session.get(url, params=params, timeout=timeout)
                if response.status_code == 429:
                    warn("rate_limited", url=url, attempt=attempt)
                    time.sleep(base * (2**attempt) + random.uniform(0, jitter))
                    continue
                response.raise_for_status()
                return response.json()
            except Exception as exc:
                last_exc = exc
                if attempt + 1 < attempts:
                    time.sleep(base * (2**attempt) + random.uniform(0, jitter))
        raise RuntimeError(f"GET failed after {attempts} attempts: {url}") from last_exc

    def head(self, url: str) -> tuple[int, float | None]:
        # Robots is enforced globally, including health probes.
        if not self._robots_allowed(url):
            warn("robots_disallowed_probe", url=url)
            raise RobotsDisallowed(f"robots.txt disallows {url}")
        self.quota.allow(1)
        self._pace(url)
        start = time.monotonic()
        response = self.session.head(
            url, timeout=float(self.politeness["timeout_seconds"]), allow_redirects=True
        )
        return response.status_code, (time.monotonic() - start) * 1000

    def probe(self, url: str) -> dict[str, Any]:
        """HEAD first, then GET with Range bytes=0-1024 when HEAD is unsupported.

        Classifies 403/429/timeout as geo_or_waf_blocked so a US runner IP does not
        falsely archive a Romanian endpoint that blocks foreign traffic.
        """
        mode = "head"
        try:
            code, latency = self.head(url)
        except RobotsDisallowed:
            return {
                "code": None,
                "latency_ms": None,
                "mode": "not_probed",
                "classification": "geo_or_waf_blocked",
                "reason": "robots_disallowed",
                "skip": True,
            }
        except Exception as exc:
            name = type(exc).__name__
            if "Timeout" in name or "Timeout" in str(exc):
                return {
                    "code": None,
                    "latency_ms": None,
                    "mode": mode,
                    "classification": "geo_or_waf_blocked",
                    "reason": "timeout",
                    "skip": True,
                }
            return {
                "code": None,
                "latency_ms": None,
                "mode": mode,
                "classification": "geo_or_waf_blocked",
                "reason": f"transport_error:{name}",
                "skip": True,
            }

        # Some portals (e.g. bnr.ro docs pages) answer 404 to HEAD but 200 to GET.
        if code in (404, 405, 501):
            mode = "get_range"
            self.quota.allow(1)
            self._pace(url)
            start = time.monotonic()
            try:
                response = self.session.get(
                    url,
                    headers={"Range": "bytes=0-1024"},
                    stream=True,
                    timeout=float(self.politeness["timeout_seconds"]),
                    allow_redirects=True,
                )
                code = response.status_code
                latency = (time.monotonic() - start) * 1000
                response.close()
            except Exception as exc:
                return {
                    "code": None,
                    "latency_ms": None,
                    "mode": mode,
                    "classification": "geo_or_waf_blocked",
                    "reason": f"transport_error:{type(exc).__name__}",
                    "skip": True,
                }

        if code in (403, 429):
            classification = "geo_or_waf_blocked"
        elif code in (404, 410):
            classification = "dead"
        elif code >= 500:
            classification = "transient"
        elif 200 <= code < 400:
            classification = "healthy"
        else:
            classification = "unknown"
        return {
            "code": code,
            "latency_ms": latency,
            "mode": mode,
            "classification": classification,
            "reason": f"http_{code}",
            "skip": classification == "geo_or_waf_blocked",
        }


class FakeClient:
    """Offline client for tests. url -> JSON payload."""

    def __init__(self, responses: dict[str, Any]):
        self.responses = responses
        self.calls: list[tuple[str, dict[str, Any] | None]] = []

    def get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        self.calls.append((url, params))
        key = url
        if key not in self.responses and params:
            from urllib.parse import urlencode

            key = url + "?" + urlencode(params)
        if key not in self.responses:
            raise KeyError(f"no fake response for {key}")
        return self.responses[key]

    def head(self, url: str) -> tuple[int, float | None]:
        return 200, 12.0
