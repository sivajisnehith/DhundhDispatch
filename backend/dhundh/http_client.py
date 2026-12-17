"""Minimal JSON-over-HTTP GET with timeouts and bounded, jittered retries.

Stdlib only so the Lambda package needs no third-party dependencies.
"""
from __future__ import annotations

import json
import logging
import random
import time
import urllib.error
import urllib.request
from typing import Any, Callable

log = logging.getLogger(__name__)

USER_AGENT = "DhundhDispatch/0.1 (fog-aware dispatch planner)"
DEFAULT_TIMEOUT_S = 10.0
MAX_ATTEMPTS = 3
BASE_BACKOFF_S = 0.5
RETRIABLE_STATUS = {429, 500, 502, 503, 504}

JsonGetter = Callable[[str], Any]


class UpstreamError(RuntimeError):
    """A dependency (OSRM, Open-Meteo) failed or returned something unusable."""


def get_json(url: str, timeout_s: float = DEFAULT_TIMEOUT_S,
             max_attempts: int = MAX_ATTEMPTS, sleep: Callable[[float], None] = time.sleep) -> Any:
    """GET `url` and decode JSON. Retries only timeouts, connection errors, 429 and 5xx."""
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=timeout_s) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code not in RETRIABLE_STATUS:
                raise UpstreamError(f"HTTP {exc.code} from {_host(url)}") from exc
            last_error = exc
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last_error = exc
        except json.JSONDecodeError as exc:
            raise UpstreamError(f"invalid JSON from {_host(url)}") from exc

        if attempt < max_attempts:
            delay = BASE_BACKOFF_S * (2 ** (attempt - 1)) * random.uniform(0.5, 1.5)
            log.warning("request to %s failed (%s); retry %d/%d in %.2fs",
                        _host(url), last_error, attempt, max_attempts - 1, delay)
            sleep(delay)

    raise UpstreamError(f"{_host(url)} unreachable after {max_attempts} attempts: {last_error}") from last_error


def _host(url: str) -> str:
    return urllib.request.urlparse(url).netloc
