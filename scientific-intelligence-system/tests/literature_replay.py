"""Replay transport for Crossref, DataCite, Europe PMC and PubMed.

Europe PMC and PubMed answers were recorded by scripts/record_literature_fixtures.py,
each with the exact request (path + query parameters) the connector issued. These are
REPLAYED RECORDINGS of the real services, not the live services: they prove the
connectors handle real payloads, not that the network path works today (``live`` tests).

A request that was not recorded fails loudly, so the default run never reaches the network.
"""

import json
from pathlib import Path
from typing import Any

import httpx

from tests.crossref_replay import replay_transport as crossref_transport

FIXTURES = Path(__file__).resolve().parent / "fixtures"

JOURNAL_PMID = "25093879"       # same work as crossref_replay.JOURNAL_DOI
RETRACTED_PMID = "9500320"      # same work as crossref_replay.RETRACTED_DOI
UNKNOWN_PMID = "999999999"
EPMC_PREPRINT_DOI = "10.64898/2026.10.01.756011"
OPEN_ACCESS_PMCID = "PMC13802926"
OPEN_ACCESS_DOI = "10.3390/jfb17110543"
OPEN_ACCESS_PMID = "43082990"
SEARCH_QUERY = "3D bioprinting of tissues and organs"
DATACITE_DOI = "10.1594/pangaea.902516"


FULL_TEXT = json.loads((FIXTURES / "europepmc" / "fulltext.json").read_text(encoding="utf-8"))
FULL_TEXT_XML = (FIXTURES / "europepmc" / "fulltext.xml").read_text(encoding="utf-8")
FULL_TEXT_PASSAGES = 18  # in the recorded excerpt: 16 paragraphs + 2 captions


def _recordings(folder: str) -> list[dict[str, Any]]:
    loaded = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((FIXTURES / folder).glob("*.json"))
    ]
    return [recording for recording in loaded if "params" in recording]


def replay_transport() -> httpx.MockTransport:
    crossref = crossref_transport()
    recorded = {
        "api.datacite.org": _recordings("datacite"),
        "www.ebi.ac.uk": _recordings("europepmc"),
        "eutils.ncbi.nlm.nih.gov": _recordings("pubmed"),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host == "api.crossref.org":
            if request.url.path == f"/works/{DATACITE_DOI}":
                # This recorded DataCite DOI was checked against Crossref and returned 404.
                return httpx.Response(404)
            return crossref.handle_request(request)
        if host == "www.ebi.ac.uk" and request.url.path == FULL_TEXT["path"]:
            # As the real service does: XML only, 406 for clients that ask for JSON.
            if "xml" not in request.headers.get("accept", ""):
                return httpx.Response(406)
            return httpx.Response(
                200, text=FULL_TEXT_XML, headers={"content-type": "application/xml"}
            )
        if host == "www.ebi.ac.uk" and request.url.path.endswith("/fullTextXML"):
            # Excerpts recorded by scripts/record_flow_fixtures.py, one per article.
            recorded_xml = FIXTURES / "europepmc" / "fulltext" / (
                request.url.path.split("/")[-2] + ".xml"
            )
            if recorded_xml.is_file() and "xml" in request.headers.get("accept", ""):
                return httpx.Response(
                    200, text=recorded_xml.read_text(encoding="utf-8"),
                    headers={"content-type": "application/xml"},
                )
        params = dict(request.url.params)
        for recording in recorded.get(host, []):
            if recording["path"] == request.url.path and recording["params"] == params:
                return httpx.Response(recording["status"], json=recording["body"])
        raise AssertionError(f"unrecorded request: {request.method} {request.url}")

    return httpx.MockTransport(handler)
