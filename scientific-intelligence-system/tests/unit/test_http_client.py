"""HTTP layer behaviour, with a scripted transport and a fake clock (no network, no waiting)."""

from collections.abc import Callable

import httpx
import pytest

from sis.connectors.http import ConnectorUnavailableError, HttpClient


class Harness:
    def __init__(self, *responses: httpx.Response | Exception, min_interval: float = 0.0) -> None:
        self.queue = list(responses)
        self.sleeps: list[float] = []
        self.now = 1000.0
        self.client = HttpClient(
            "https://example.test",
            user_agent="test-agent",
            min_interval_seconds=min_interval,
            transport=httpx.MockTransport(self._handle),
            sleep=self._sleep,
            clock=lambda: self.now,
        )

    def _handle(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["User-Agent"] == "test-agent"
        item = self.queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def _sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


OK = lambda: httpx.Response(200, json={"message": "ok"})  # noqa: E731


def test_success_is_returned_and_cached() -> None:
    h = Harness(OK())
    assert h.client.get_json("/a") == {"message": "ok"}
    assert h.client.get_json("/a") == {"message": "ok"}  # served from cache: queue is empty
    assert h.client.requests_sent == 1


def test_404_means_absent_and_is_cached() -> None:
    h = Harness(httpx.Response(404))
    assert h.client.get_json("/missing") is None
    assert h.client.get_json("/missing") is None
    assert h.client.requests_sent == 1 and h.sleeps == []


def test_cache_expires_after_ttl() -> None:
    h = Harness(OK(), OK())
    h.client.get_json("/a")
    h.now += 86_401
    h.client.get_json("/a")
    assert h.client.requests_sent == 2


def test_different_params_are_different_cache_entries() -> None:
    h = Harness(OK(), OK())
    h.client.get_json("/works", {"q": "one"})
    h.client.get_json("/works", {"q": "two"})
    assert h.client.requests_sent == 2


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_transient_errors_are_retried_with_backoff(status: int) -> None:
    h = Harness(httpx.Response(status), httpx.Response(status), OK())
    assert h.client.get_json("/a") == {"message": "ok"}
    assert h.client.requests_sent == 3
    assert h.sleeps == [0.5, 1.0]


def test_retry_after_header_is_honoured() -> None:
    h = Harness(httpx.Response(429, headers={"Retry-After": "7"}), OK())
    h.client.get_json("/a")
    assert h.sleeps == [7.0]


def test_excessive_retry_after_gives_up_instead_of_blocking() -> None:
    h = Harness(httpx.Response(429, headers={"Retry-After": "3600"}), OK())
    with pytest.raises(ConnectorUnavailableError, match="rate limited"):
        h.client.get_json("/a")
    assert h.client.requests_sent == 1


def test_outage_raises_unavailable_never_returns_none() -> None:
    """The distinction that matters: an outage must not look like 'record does not exist'."""
    h = Harness(*(httpx.ConnectError("boom") for _ in range(3)))
    with pytest.raises(ConnectorUnavailableError, match="ConnectError"):
        h.client.get_json("/a")
    assert h.client.requests_sent == 3


def test_timeouts_are_retried_then_reported() -> None:
    h = Harness(httpx.ReadTimeout("slow"), OK())
    assert h.client.get_json("/a") == {"message": "ok"}
    assert h.client.requests_sent == 2


def test_failures_are_not_cached() -> None:
    h = Harness(*(httpx.Response(503) for _ in range(3)), OK())
    with pytest.raises(ConnectorUnavailableError):
        h.client.get_json("/a")
    assert h.client.get_json("/a") == {"message": "ok"}  # recovered on the next call


def test_non_retryable_status_fails_immediately() -> None:
    h = Harness(httpx.Response(400), OK())
    with pytest.raises(ConnectorUnavailableError, match="HTTP 400"):
        h.client.get_json("/a")
    assert h.client.requests_sent == 1 and h.sleeps == []


@pytest.mark.parametrize(
    "response",
    [
        lambda: httpx.Response(200, text="<html>not json</html>"),
        lambda: httpx.Response(200, json=[1]),
    ],
)
def test_malformed_bodies_are_errors_not_data(response: Callable[[], httpx.Response]) -> None:
    h = Harness(response())
    with pytest.raises(ConnectorUnavailableError, match="JSON"):
        h.client.get_json("/a")


def test_requests_are_spaced_by_the_minimum_interval() -> None:
    h = Harness(OK(), OK(), min_interval=0.25)
    h.client.get_json("/a")
    h.now += 0.1  # only 0.1 s elapsed since the first request
    h.client.get_json("/b")
    assert h.sleeps == [pytest.approx(0.15)]
