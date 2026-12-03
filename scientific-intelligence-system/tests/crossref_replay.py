"""Replay transport: serves the Crossref responses recorded by
scripts/record_crossref_fixtures.py. These are REPLAYED RECORDINGS, not the live service:
they prove the connector handles real payloads, not that the network path works today
(that is what the ``live``-marked tests are for).

Any request that was not recorded fails loudly, so the default test run can never reach
the network by accident.
"""

import json
from pathlib import Path
from typing import Any

import httpx

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "crossref"

JOURNAL_DOI = "10.1038/nbt.2958"
RETRACTED_DOI = "10.1016/s0140-6736(97)11096-0"
PREPRINT_DOI = "10.31224/osf.io/c7hsj"
UNKNOWN_DOI = "10.5555/sis-fixture-this-doi-is-not-registered"
SEARCH_QUERY = "3D bioprinting of tissues and organs"


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return data


def replay_transport() -> httpx.MockTransport:
    works = {
        f"/works/{fixture['doi']}": fixture
        for fixture in map(load, ("journal_article", "retracted_article", "preprint",
                                  "unknown_doi"))
    }
    search = load("search")

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in works:
            fixture = works[path]
            if fixture["status"] == 404:
                return httpx.Response(404, text="Resource not found.")
            return httpx.Response(200, json=fixture["body"])
        if path == "/works" and request.url.params.get("query.bibliographic") == search["query"]:
            return httpx.Response(200, json=search["body"])
        raise AssertionError(f"unrecorded Crossref request: {request.method} {request.url}")

    return httpx.MockTransport(handler)
