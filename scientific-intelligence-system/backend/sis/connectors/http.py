"""Shared HTTP layer for literature connectors: timeouts, bounded retries with backoff,
client-side rate limiting and a small TTL cache.

Two outcomes are kept strictly apart, because confusing them would let an outage look
like "this reference does not exist":
- ``None``                       -> the source answered 404: the record does not exist.
- ``ConnectorUnavailableError``  -> the source could not be consulted. Nothing is known.
"""

import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from typing import Any

import httpx


class ConnectorUnavailableError(RuntimeError):
    """The external source failed or refused; the answer is unknown, not negative."""


_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
_MAX_RETRY_AFTER_SECONDS = 30.0
_MAX_TEXT_BYTES = 20 * 1024 * 1024


def _decode_json(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError as exc:
        raise ConnectorUnavailableError("source returned invalid JSON") from exc
    if not isinstance(body, dict):
        raise ConnectorUnavailableError("source returned unexpected JSON")
    return body


def _decode_text(response: httpx.Response) -> str:
    if len(response.content) > _MAX_TEXT_BYTES:
        raise ConnectorUnavailableError("source returned a document larger than the size limit")
    return response.text




class HttpClient:
    def __init__(
        self,
        base_url: str,
        *,
        user_agent: str,
        timeout_seconds: float = 10.0,
        max_attempts: int = 3,
        min_interval_seconds: float = 0.25,
        cache_ttl_seconds: float = 86_400.0,
        cache_max_entries: int = 512,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout_seconds,
            headers={"User-Agent": user_agent, "Accept": "application/json"},
            transport=transport,
            follow_redirects=False,
        )
        self._max_attempts = max_attempts
        self._min_interval = min_interval_seconds
        self._cache_ttl = cache_ttl_seconds
        self._cache_max = cache_max_entries
        self._sleep = sleep
        self._clock = clock
        self._lock = threading.Lock()
        self._last_request_at: float | None = None
        self._cache: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self.requests_sent = 0  # network calls actually made (cache hits excluded)

    def close(self) -> None:
        self._client.close()

    def _throttle(self) -> None:
        if self._last_request_at is not None:
            wait = self._min_interval - (self._clock() - self._last_request_at)
            if wait > 0:
                self._sleep(wait)
        self._last_request_at = self._clock()

    def _retry_delay(self, response: httpx.Response | None, attempt: int) -> float:
        if response is not None:
            header = response.headers.get("Retry-After", "")
            if header.isdigit():
                delay = float(header)
                if delay > _MAX_RETRY_AFTER_SECONDS:
                    raise ConnectorUnavailableError(
                        f"source asked to wait {delay:.0f}s (rate limited); not retrying"
                    )
                return delay
        return float(0.5 * 2**attempt)

    def get_json(
        self, path: str, params: Mapping[str, str | int] | None = None
    ) -> dict[str, Any] | None:
        """GET a JSON document. Returns None on 404; raises ConnectorUnavailableError
        when the source cannot be consulted after bounded retries."""
        result: dict[str, Any] | None = self._get(
            path, params, _decode_json, "json", "application/json"
        )
        return result

    def get_text(self, path: str, params: Mapping[str, str | int] | None = None) -> str | None:
        """GET a text document (e.g. XML), with the same guarantees as ``get_json``."""
        result: str | None = self._get(
            path, params, _decode_text, "text", "application/xml, text/xml, text/plain"
        )
        return result

    def _get(
        self, path: str, params: Mapping[str, str | int] | None,
        decode: Callable[[httpx.Response], Any], kind: str, accept: str,
    ) -> Any:
        query = "&".join(f"{k}={v}" for k, v in sorted((params or {}).items()))
        key = f"{kind} {path}?{query}"
        with self._lock:  # one request at a time: simple and respectful of the source
            cached = self._cache.get(key)
            if cached is not None and self._clock() - cached[0] < self._cache_ttl:
                self._cache.move_to_end(key)
                return cached[1]

            last_problem = "no attempt made"
            for attempt in range(self._max_attempts):
                self._throttle()
                response: httpx.Response | None = None
                try:
                    self.requests_sent += 1
                    response = self._client.get(
                        path, params=dict(params or {}), headers={"Accept": accept}
                    )
                except httpx.HTTPError as exc:
                    last_problem = f"{type(exc).__name__}: {exc}"
                else:
                    if response.status_code == 404:
                        return self._store(key, None)
                    if response.status_code == 200:
                        return self._store(key, decode(response))
                    last_problem = f"HTTP {response.status_code}"
                    if response.status_code not in _RETRYABLE_STATUS:
                        break
                if attempt + 1 < self._max_attempts:
                    self._sleep(self._retry_delay(response, attempt))
            raise ConnectorUnavailableError(f"source unavailable: {last_problem}")

    def _store(self, key: str, value: Any) -> Any:
        self._cache[key] = (self._clock(), value)
        self._cache.move_to_end(key)
        while len(self._cache) > self._cache_max:
            self._cache.popitem(last=False)
        return value
