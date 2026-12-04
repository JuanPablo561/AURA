"""Reference verification through the authenticated API and recorded responses."""

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from sis.api.app import create_app
from sis.core.config import Settings
from tests.conftest import BOB, make_settings
from tests.crossref_replay import JOURNAL_DOI, UNKNOWN_DOI
from tests.literature_replay import (
    DATACITE_DOI,
    JOURNAL_PMID,
    RETRACTED_PMID,
    UNKNOWN_PMID,
    replay_transport,
)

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


def test_datacite_fallback_verifies_doi_and_cited_title(client: TestClient) -> None:
    cited_title = "Isotopes analysis of Neogloboquadrina dutertrei from ODP Site 202-1238"
    raw_doi = f"https://doi.org/{DATACITE_DOI.upper()}"
    response = client.post(PATH, headers=BOB, json={"references": [
        {"doi": raw_doi, "title": cited_title},
        {"doi": DATACITE_DOI, "title": "A different title"},
        {"doi": UNKNOWN_DOI},
    ]})
    assert response.status_code == 200
    found, mismatch, missing = response.json()["results"]
    assert found["status"] == "found" and found["source"] == "datacite"
    assert found["input_doi"] == raw_doi and found["normalized_doi"] == DATACITE_DOI
    assert found["title_similarity"] == 1.0
    document = found["document"]
    assert document["title"] == cited_title and document["doi"] == DATACITE_DOI
    assert document["authors"][0] == "Patricia Povea" and document["year"] == 2023
    assert document["license"] == "https://creativecommons.org/licenses/by/4.0/legalcode"
    assert document["publication_type"] == "unknown"
    assert document["provenance"]["source"] == "datacite"
    assert document["provenance"]["method"] == "GET /dois/10.1594%2Fpangaea.902516"
    assert document["provenance"]["retrieved_at"]
    assert mismatch["status"] == "found_title_mismatch"
    assert missing["status"] == "not_found" and missing["document"] is None
    assert all(name in missing["detail"].lower() for name in ("crossref", "datacite"))


@pytest.mark.parametrize("host", ["api.crossref.org", "api.datacite.org"])
def test_doi_outage_does_not_report_an_absent_record(settings: Settings, host: str) -> None:
    recordings = replay_transport()
    hosts = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        if request.url.host == host:
            return httpx.Response(502)
        return recordings.handle_request(request)

    with TestClient(create_app(settings, http_transport=httpx.MockTransport(handler))) as client:
        response = client.post(PATH, headers=BOB, json={"references": [{"doi": DATACITE_DOI}]})
    assert response.status_code == 200
    result = response.json()["results"][0]
    assert result["status"] == "source_unavailable" and result["document"] is None
    assert f"api.{result['source']}.org" == host
    assert "unknown" in result["detail"].lower()
    if host == "api.crossref.org":
        assert "api.datacite.org" not in hosts


@pytest.mark.parametrize(("dates", "status"), [
    ([], "found_title_mismatch"),
    ([{"dateType": "Withdrawn", "date": "2024-06-02"}], "found_retracted"),
])
def test_datacite_withdrawal_requires_explicit_metadata(
    settings: Settings, dates: list[dict[str, str]], status: str,
) -> None:
    # Synthetic metadata tests classification without alleging retraction of a real work.
    doi = "10.5555/sis-test-datacite-withdrawal"
    settings = settings.model_copy(update={"connector_contact_email": "research@example.org"})

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            return httpx.Response(404)
        assert request.url.host == "api.datacite.org"
        assert "research@example.org" not in request.headers["User-Agent"]
        return httpx.Response(200, json={"data": {"attributes": {
            "doi": doi,
            "titles": [{"title": "Test title"}],
            "dates": dates,
            "types": {"resourceTypeGeneral": "Preprint"},
            "relatedIdentifiers": [{"relationType": "IsObsoletedBy"}],
        }}})

    with TestClient(create_app(settings, http_transport=httpx.MockTransport(handler))) as client:
        response = client.post(PATH, headers=BOB, json={"references": [
            {"doi": doi, "title": "An unrelated title"},
        ]})
    assert response.status_code == 200
    result = response.json()["results"][0]
    assert result["status"] == status
    assert result["document"]["publication_type"] == ("retracted" if dates else "preprint")
    if dates:
        assert "withdrawal date" in result["detail"]


def test_datacite_wrong_doi_is_an_unexpected_response(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.crossref.org":
            return httpx.Response(404)
        return httpx.Response(200, json={"data": {"attributes": {
            "doi": JOURNAL_DOI, "titles": [{"title": "An unrelated record"}],
        }}})

    with TestClient(create_app(settings, http_transport=httpx.MockTransport(handler))) as client:
        response = client.post(PATH, headers=BOB, json={"references": [{"doi": DATACITE_DOI}]})
    assert response.status_code == 200
    result = response.json()["results"][0]
    assert result["status"] == "source_unavailable" and result["document"] is None
    assert "unexpected DOI" in result["detail"]


def test_doi_suffix_is_sent_as_one_encoded_identifier(settings: Settings) -> None:
    doi = "10.5555/example/text?part#section"

    def handler(request: httpx.Request) -> httpx.Response:
        path = b"10.5555%2Fexample%2Ftext%3Fpart%23section"
        if request.url.host == "api.crossref.org":
            assert request.url.raw_path == b"/works/" + path
            return httpx.Response(404)
        assert request.url.host == "api.datacite.org"
        assert request.url.raw_path == b"/dois/" + path
        return httpx.Response(200, json={"data": {"attributes": {
            "doi": doi, "titles": [{"title": "Test title"}],
        }}})

    with TestClient(create_app(settings, http_transport=httpx.MockTransport(handler))) as client:
        response = client.post(PATH, headers=BOB, json={"references": [{"doi": doi}]})
    assert response.status_code == 200
    result = response.json()["results"][0]
    assert result["status"] == "found" and result["document"]["doi"] == doi


@pytest.mark.live
def test_live_datacite_fallback(tmp_path: Path) -> None:
    with TestClient(create_app(make_settings(tmp_path))) as client:
        response = client.post(PATH, headers=BOB, json={"references": [
            {"doi": f"https://doi.org/{DATACITE_DOI.upper()}"},
            {"doi": UNKNOWN_DOI},
        ]})
    assert response.status_code == 200
    found, missing = response.json()["results"]
    assert found["source"] == "datacite" and found["status"] == "found"
    assert found["document"]["doi"] == DATACITE_DOI
    assert missing["status"] == "not_found" and missing["document"] is None
