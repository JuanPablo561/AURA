"""Reference verification through the authenticated API and recorded responses."""

import httpx
import pytest
from fastapi.testclient import TestClient

from sis.api.app import create_app
from sis.core.config import Settings
from tests.conftest import BOB
from tests.crossref_replay import JOURNAL_DOI
from tests.literature_replay import JOURNAL_PMID, RETRACTED_PMID, UNKNOWN_PMID, replay_transport

PATH = "/api/v1/references/verify"


def test_verify_mixed_doi_and_pmid_references(client: TestClient) -> None:
    response = client.post(PATH, headers=BOB, json={"references": [
        {"pmid": f" PMID: {JOURNAL_PMID} ", "title": "3D bioprinting of tissues and organs"},
        {"doi": JOURNAL_DOI},
        {"pmid": JOURNAL_PMID, "title": "Properties of aluminum alloys"},
        {"pmid": RETRACTED_PMID, "title": "Properties of aluminum alloys"},
        {"pmid": UNKNOWN_PMID},
        {"pmid": "bad-pmid"},
    ]})
    assert response.status_code == 200
    body = response.json()
    records = body["results"]
    assert [record["source"] for record in records] == [
        "pubmed", "crossref", "pubmed", "pubmed", "pubmed", "pubmed",
    ]
    assert [record["status"] for record in records] == [
        "found", "found", "found_title_mismatch", "found_retracted", "not_found",
        "invalid_identifier",
    ]
    assert body["summary"] == {
        "found": 2, "found_title_mismatch": 1, "found_retracted": 1,
        "not_found": 1, "invalid_identifier": 1,
    }
    assert records[0]["input_pmid"] == f" PMID: {JOURNAL_PMID} "
    assert records[0]["normalized_pmid"] == JOURNAL_PMID
    assert records[0]["title_similarity"] == 1.0
    assert records[0]["document"]["provenance"]["source"] == "pubmed"
    assert records[1]["input_doi"] == records[1]["normalized_doi"] == JOURNAL_DOI
    assert "input_pmid" not in records[1]
    assert records[-1]["normalized_pmid"] is None


@pytest.mark.parametrize("reference", [{}, {"doi": JOURNAL_DOI, "pmid": JOURNAL_PMID}])
def test_verification_requires_one_identifier(
    client: TestClient, reference: dict[str, str]
) -> None:
    response = client.post(PATH, headers=BOB, json={"references": [reference]})
    assert response.status_code == 422


def test_verification_requires_authentication(client: TestClient) -> None:
    response = client.post(PATH, json={"references": [{"pmid": JOURNAL_PMID}]})
    assert response.status_code == 401


def test_verification_screens_titles_before_outbound_requests(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Blocked request consulted an external source: {request.url}")

    with TestClient(create_app(settings, http_transport=httpx.MockTransport(handler))) as client:
        response = client.post(PATH, headers=BOB, json={"references": [
            {"doi": JOURNAL_DOI},
            {"pmid": JOURNAL_PMID, "title": "How to increase pathogenicity"},
        ]})
    assert response.status_code == 403


def test_pubmed_outage_does_not_discard_crossref_result(settings: Settings) -> None:
    recordings = replay_transport()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "eutils.ncbi.nlm.nih.gov":
            return httpx.Response(503)
        return recordings.handle_request(request)

    with TestClient(create_app(settings, http_transport=httpx.MockTransport(handler))) as client:
        response = client.post(PATH, headers=BOB, json={"references": [
            {"pmid": JOURNAL_PMID}, {"doi": JOURNAL_DOI},
        ]})
    assert response.status_code == 200
    body = response.json()
    assert body["summary"] == {"source_unavailable": 1, "found": 1}
    assert body["results"][0]["document"] is None
    assert "unknown" in body["results"][0]["detail"].lower()
