"""Crossref connector and reference verification.

Default tests REPLAY responses recorded from the real API (tests/fixtures/crossref); they
do not touch the network. Tests marked ``live`` call api.crossref.org and are run only
with:  pytest -m live
"""

import httpx
import pytest
from fastapi.testclient import TestClient

from sis.connectors.crossref import (
    DEFAULT_BASE_URL,
    CrossrefConnector,
    InvalidDoiError,
    normalize_doi,
    title_similarity,
    user_agent,
)
from sis.connectors.http import ConnectorUnavailableError, HttpClient
from sis.contracts import PublicationType
from sis.services.references import ReferenceInput, ReferenceStatus, verify_reference
from tests.conftest import BOB
from tests.crossref_replay import (
    JOURNAL_DOI,
    PREPRINT_DOI,
    RETRACTED_DOI,
    SEARCH_QUERY,
    UNKNOWN_DOI,
    replay_transport,
)


def _connector(transport: httpx.BaseTransport | None = None) -> CrossrefConnector:
    http = HttpClient(
        DEFAULT_BASE_URL, user_agent=user_agent(), min_interval_seconds=0.0,
        transport=transport or replay_transport(), sleep=lambda _: None,
    )
    return CrossrefConnector(http)


def _down() -> httpx.MockTransport:
    return httpx.MockTransport(lambda request: httpx.Response(503))


# ---- DOI handling ----


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("10.1038/nbt.2958", "10.1038/nbt.2958"),
        ("  https://doi.org/10.1038/NBT.2958 ", "10.1038/nbt.2958"),
        ("doi:10.1038/nbt.2958", "10.1038/nbt.2958"),
        ("http://dx.doi.org/10.1016/S0140-6736(97)11096-0", "10.1016/s0140-6736(97)11096-0"),
    ],
)
def test_doi_normalisation(raw: str, expected: str) -> None:
    assert normalize_doi(raw) == expected


@pytest.mark.parametrize("raw", ["", "nbt.2958", "11.1038/x", "10.12/x", "10.1038/", "10.1038/a b"])
def test_malformed_dois_are_rejected(raw: str) -> None:
    with pytest.raises(InvalidDoiError):
        normalize_doi(raw)


def test_no_contact_address_is_sent_unless_configured() -> None:
    assert "mailto" not in user_agent() and "@" not in user_agent()
    assert user_agent("lab@example.org").endswith("mailto:lab@example.org")


# ---- mapping of real (recorded) payloads ----


def test_journal_article_is_mapped_with_provenance() -> None:
    document = _connector().fetch(f"https://doi.org/{JOURNAL_DOI.upper()}")
    assert document is not None
    assert document.doi == JOURNAL_DOI
    assert document.title == "3D bioprinting of tissues and organs"
    assert document.authors == ["Sean V Murphy", "Anthony Atala"]
    assert document.year == 2014
    assert document.journal == "Nature Biotechnology"
    assert document.publication_type is PublicationType.PEER_REVIEWED
    assert document.source_connector == "crossref"
    assert document.provenance.source == "crossref"
    assert document.provenance.retrieved_at is not None
    assert document.provenance.method == f"GET /works/{JOURNAL_DOI}"
    assert document.provenance.is_synthetic is False


def test_retraction_notice_is_detected() -> None:
    document = _connector().fetch(RETRACTED_DOI)
    assert document is not None
    assert document.publication_type is PublicationType.RETRACTED
    assert document.journal == "The Lancet" and document.year == 1998
    assert len(document.authors) == 13


def test_preprint_is_distinguished_from_journal_articles() -> None:
    document = _connector().fetch(PREPRINT_DOI)
    assert document is not None
    assert document.publication_type is PublicationType.PREPRINT
    assert document.journal is None


def test_unregistered_doi_returns_none_not_an_invented_record() -> None:
    assert _connector().fetch(UNKNOWN_DOI) is None


def test_outage_is_an_error_not_a_missing_record() -> None:
    with pytest.raises(ConnectorUnavailableError):
        _connector(_down()).fetch(JOURNAL_DOI)


@pytest.mark.parametrize("body", [{}, {"message": {"DOI": RETRACTED_DOI}}])
def test_unexpected_doi_lookup_is_an_error_not_a_missing_record(body: dict) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    with pytest.raises(ConnectorUnavailableError):
        _connector(transport).fetch(JOURNAL_DOI)


def test_search_returns_only_records_that_carry_a_doi() -> None:
    documents = _connector().search(SEARCH_QUERY, limit=3)
    assert len(documents) == 3
    assert all(d.doi and d.doi.startswith("10.") and d.source_connector == "crossref"
               for d in documents)


# ---- reference verification ----


def test_search_drops_supplementary_file_records() -> None:
    article = {"DOI": "10.1000/real", "type": "journal-article", "title": ["A"]}
    supplement = {"DOI": "10.1000/real.s001", "type": "component", "title": ["A (SI)"]}
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"message": {"items": [article, supplement]}})
    )
    assert [d.doi for d in _connector(transport).search("anything", limit=5)] == ["10.1000/real"]


def test_search_still_returns_works_when_supplements_rank_first() -> None:
    """Seen live on 2026-12-03: for some queries Crossref's top rows are all supplementary
    files, which left the search empty although thousands of works matched."""
    ranked = [{"DOI": f"10.1000/w{i}.s001", "type": "component", "title": ["SI"]}
              for i in range(4)]
    ranked += [{"DOI": f"10.1000/w{i}", "type": "journal-article", "title": ["A"]}
               for i in range(8)]

    def handler(request: httpx.Request) -> httpx.Response:
        rows = int(request.url.params["rows"])  # the service honours the requested size
        return httpx.Response(200, json={"message": {"items": ranked[:rows]}})

    found = _connector(httpx.MockTransport(handler)).search("anything", limit=2)
    assert [d.doi for d in found] == ["10.1000/w0", "10.1000/w1"]  # in rank order, capped


def test_title_similarity_is_deterministic_and_bounded() -> None:
    real = "3D bioprinting of tissues and organs"
    assert title_similarity("3D Bioprinting of Tissues & Organs!", real.replace(" and", "")) == 1
    assert title_similarity(real, "Quantum error correction") < 0.5


def test_existing_reference_is_found() -> None:
    check = verify_reference(
        ReferenceInput(doi=JOURNAL_DOI, title="3D bioprinting of tissues and organs"), _connector()
    )
    assert check.status is ReferenceStatus.FOUND
    assert check.title_similarity == 1.0 and check.document is not None
    assert "Existence only" in check.detail


def test_real_doi_with_wrong_title_is_flagged() -> None:
    """A fabricated citation often pairs a real DOI with an invented title."""
    check = verify_reference(
        ReferenceInput(doi=JOURNAL_DOI, title="Rheology of alginate bioinks under extrusion"),
        _connector(),
    )
    assert check.status is ReferenceStatus.FOUND_TITLE_MISMATCH
    assert check.title_similarity is not None and check.title_similarity < 0.9
    assert check.document is not None  # the real record is shown so the user can compare


def test_retracted_reference_is_reported_as_retracted() -> None:
    check = verify_reference(ReferenceInput(doi=RETRACTED_DOI), _connector())
    assert check.status is ReferenceStatus.FOUND_RETRACTED


def test_unregistered_and_malformed_references() -> None:
    assert verify_reference(ReferenceInput(doi=UNKNOWN_DOI), _connector()).status is (
        ReferenceStatus.NOT_FOUND
    )
    malformed = verify_reference(ReferenceInput(doi="not-a-doi"), _connector())
    assert malformed.status is ReferenceStatus.INVALID_IDENTIFIER
    assert malformed.normalized_doi is None


def test_outage_yields_unknown_never_not_found() -> None:
    check = verify_reference(ReferenceInput(doi=JOURNAL_DOI), _connector(_down()))
    assert check.status is ReferenceStatus.SOURCE_UNAVAILABLE
    assert check.document is None and "unknown" in check.detail.lower()


# ---- API ----


def test_api_fetch_work(client: TestClient) -> None:
    ok = client.get(f"/api/v1/literature/crossref/works/{JOURNAL_DOI}", headers=BOB)
    assert ok.status_code == 200 and ok.json()["doi"] == JOURNAL_DOI
    # DOIs with parentheses and slashes survive the path parameter.
    retracted = client.get(f"/api/v1/literature/crossref/works/{RETRACTED_DOI}", headers=BOB)
    assert retracted.json()["publication_type"] == "retracted"
    unknown = client.get(f"/api/v1/literature/crossref/works/{UNKNOWN_DOI}", headers=BOB)
    assert unknown.status_code == 404
    assert client.get("/api/v1/literature/crossref/works/not-a-doi", headers=BOB).status_code == 422
    assert client.get(f"/api/v1/literature/crossref/works/{JOURNAL_DOI}").status_code == 401


def test_api_search(client: TestClient) -> None:
    response = client.get(
        "/api/v1/literature/crossref/search", headers=BOB, params={"q": SEARCH_QUERY, "limit": 3}
    )
    assert response.status_code == 200 and len(response.json()) == 3
    blocked = client.get(
        "/api/v1/literature/crossref/search", headers=BOB,
        params={"q": "how to increase pathogenicity"},
    )
    assert blocked.status_code == 403  # safety screening runs before any external call


def test_api_verify_references_batch(client: TestClient) -> None:
    response = client.post(
        "/api/v1/references/verify",
        headers=BOB,
        json={"references": [
            {"doi": JOURNAL_DOI, "title": "3D bioprinting of tissues and organs"},
            {"doi": JOURNAL_DOI, "title": "A completely different invented title"},
            {"doi": RETRACTED_DOI},
            {"doi": UNKNOWN_DOI},
            {"doi": "garbage"},
        ]},
    )
    assert response.status_code == 200
    body = response.json()
    assert [r["status"] for r in body["results"]] == [
        "found", "found_title_mismatch", "found_retracted", "not_found", "invalid_identifier",
    ]
    assert body["summary"] == {
        "found": 1, "found_title_mismatch": 1, "found_retracted": 1, "not_found": 1,
        "invalid_identifier": 1,
    }
    assert "Does not verify that" in body["scope"]
    too_many = client.post(
        "/api/v1/references/verify", headers=BOB,
        json={"references": [{"doi": JOURNAL_DOI}] * 26},
    )
    assert too_many.status_code == 422


# ---- live (opt-in): the real network path ----


@pytest.mark.live
def test_live_crossref_known_and_unknown_doi() -> None:
    http = HttpClient(DEFAULT_BASE_URL, user_agent=user_agent())
    connector = CrossrefConnector(http)
    document = connector.fetch(JOURNAL_DOI)
    assert document is not None and document.title == "3D bioprinting of tissues and organs"
    assert connector.fetch(UNKNOWN_DOI) is None
    http.close()
