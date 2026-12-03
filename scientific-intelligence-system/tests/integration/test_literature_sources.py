"""Europe PMC and PubMed connectors, and deduplication of one work across sources.

Default tests REPLAY responses recorded from the real services (tests/fixtures/europepmc,
tests/fixtures/pubmed); they do not touch the network. Tests marked ``live`` call the
real services and run only with:  pytest -m live
"""

from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from sis.connectors import europepmc, pubmed
from sis.connectors.crossref import InvalidDoiError, user_agent
from sis.connectors.europepmc import EuropePmcConnector, classify_identifier
from sis.connectors.http import ConnectorUnavailableError, HttpClient
from sis.connectors.identifiers import InvalidIdentifierError, normalize_pmcid, normalize_pmid
from sis.connectors.pubmed import PubMedConnector
from sis.connectors.pubtypes import classify_nlm_types
from sis.contracts import (
    Provenance,
    PublicationType,
    ResearchProject,
    ScientificDocument,
)
from sis.core.config import Settings
from sis.interfaces import MemoryRepository
from sis.repositories.database import make_engine
from sis.repositories.documents import identifier_keys, merge
from sis.repositories.memory import InMemoryRepository
from sis.repositories.sql import SqlRepository
from tests.conftest import BOB
from tests.crossref_replay import JOURNAL_DOI, RETRACTED_DOI
from tests.literature_replay import (
    EPMC_PREPRINT_DOI,
    JOURNAL_PMID,
    OPEN_ACCESS_DOI,
    OPEN_ACCESS_PMCID,
    OPEN_ACCESS_PMID,
    RETRACTED_PMID,
    SEARCH_QUERY,
    UNKNOWN_PMID,
    replay_transport,
)

PROV = Provenance(source="test", created_by="tester")


def _http(base_url: str, transport: httpx.BaseTransport | None) -> HttpClient:
    return HttpClient(
        base_url, user_agent=user_agent(), min_interval_seconds=0.0,
        transport=transport or replay_transport(), sleep=lambda _: None,
    )


def _epmc(transport: httpx.BaseTransport | None = None) -> EuropePmcConnector:
    return EuropePmcConnector(_http(europepmc.DEFAULT_BASE_URL, transport))


def _pubmed(transport: httpx.BaseTransport | None = None) -> PubMedConnector:
    return PubMedConnector(_http(pubmed.DEFAULT_BASE_URL, transport))


def _down() -> httpx.MockTransport:
    return httpx.MockTransport(lambda request: httpx.Response(503))


def _answering(body: dict[str, object], seen: list[httpx.Request] | None = None) -> (
    httpx.MockTransport
):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(200, json=body)

    return httpx.MockTransport(handler)


# ---- identifiers ----


def test_pmid_and_pmcid_normalisation() -> None:
    assert normalize_pmid(" PMID: 25093879 ") == "25093879"
    assert normalize_pmcid("pmc13802926") == "PMC13802926"
    assert normalize_pmcid("PMCID:PMC42") == "PMC42"
    for bad in ("", "0", "12a", "-5", "1234567890", "25093879 OR 1"):
        with pytest.raises(InvalidIdentifierError):
            normalize_pmid(bad)
    for bad in ("PMC", "PMC0", "PMCX1", "PMC1 OR SRC:MED"):
        with pytest.raises(InvalidIdentifierError):
            normalize_pmcid(bad)


def test_europe_pmc_recognises_the_kind_of_identifier() -> None:
    assert classify_identifier("25093879") == ("pmid", "25093879")
    assert classify_identifier("pmc13802926") == ("pmcid", "PMC13802926")
    assert classify_identifier("https://doi.org/10.1038/NBT.2958") == ("doi", "10.1038/nbt.2958")
    with pytest.raises(InvalidDoiError):  # also an InvalidIdentifierError
        classify_identifier('x" OR SRC:MED')
    assert issubclass(InvalidDoiError, InvalidIdentifierError)


def test_publication_type_convention() -> None:
    assert classify_nlm_types(["Journal Article"]) is PublicationType.PEER_REVIEWED
    assert classify_nlm_types(["Journal Article", "Retracted Publication"]) is (
        PublicationType.RETRACTED
    )
    assert classify_nlm_types(["Preprint"]) is PublicationType.PREPRINT
    assert classify_nlm_types([], preprint_source=True) is PublicationType.PREPRINT
    # Items journals publish without external review are not labelled peer reviewed.
    for kind in ("Editorial", "Letter", "Comment", "Published Erratum"):
        assert classify_nlm_types(["Journal Article", kind]) is PublicationType.UNKNOWN
    assert classify_nlm_types(["Dataset"]) is PublicationType.UNKNOWN


# ---- Europe PMC: mapping of real (recorded) payloads ----


def test_europe_pmc_journal_article_by_pmid_and_by_doi() -> None:
    connector = _epmc()
    by_pmid = connector.fetch(JOURNAL_PMID)
    by_doi = connector.fetch(f"https://doi.org/{JOURNAL_DOI.upper()}")
    assert by_pmid is not None and by_doi is not None
    for document in (by_pmid, by_doi):
        assert document.doi == JOURNAL_DOI and document.pmid == JOURNAL_PMID
        assert document.title == "3D bioprinting of tissues and organs."
        assert document.authors == ["Sean V Murphy", "Anthony Atala"]
        assert document.year == 2014 and document.journal == "Nature biotechnology"
        assert document.publication_type is PublicationType.PEER_REVIEWED
        assert document.source_connector == "europe_pmc"
        assert document.provenance.source == "europe_pmc"
        assert document.provenance.retrieved_at is not None
        assert document.provenance.is_synthetic is False
    assert by_pmid.provenance.method == f"GET /search?query=EXT_ID:{JOURNAL_PMID} AND SRC:MED"


def test_europe_pmc_detects_retraction_and_preprint() -> None:
    retracted = _epmc().fetch(RETRACTED_PMID)
    assert retracted is not None
    assert retracted.publication_type is PublicationType.RETRACTED
    assert retracted.doi == RETRACTED_DOI and len(retracted.authors) == 13

    preprint = _epmc().fetch(EPMC_PREPRINT_DOI)
    assert preprint is not None
    assert preprint.publication_type is PublicationType.PREPRINT
    assert preprint.journal is None  # a preprint server is not reported as a journal
    assert preprint.pmid is None and preprint.doi == EPMC_PREPRINT_DOI


def test_europe_pmc_open_access_record_carries_pmcid_and_licence() -> None:
    document = _epmc().fetch(OPEN_ACCESS_PMCID.lower())
    assert document is not None
    assert document.pmcid == OPEN_ACCESS_PMCID
    assert document.doi == OPEN_ACCESS_DOI and document.pmid == OPEN_ACCESS_PMID
    assert document.license == "cc by"


def test_europe_pmc_unknown_record_is_none_and_outage_is_an_error() -> None:
    assert _epmc().fetch(UNKNOWN_PMID) is None
    with pytest.raises(ConnectorUnavailableError):
        _epmc(_down()).fetch(JOURNAL_PMID)


def test_europe_pmc_rejects_a_loose_match_on_another_identifier() -> None:
    """The service matches loosely; a record with a different PMID is not our record."""
    other = {"resultList": {"result": [{"pmid": "111", "source": "MED", "title": "Other"}]}}
    assert _epmc(_answering(other)).fetch("222") is None


def test_europe_pmc_search_and_records_without_identifiers() -> None:
    documents = _epmc().search(SEARCH_QUERY, limit=3)
    assert len(documents) == 3
    assert all(d.pmid and d.doi and d.source_connector == "europe_pmc" for d in documents)

    mixed = {"resultList": {"result": [
        {"source": "PAT", "id": "X1", "title": "A patent without DOI, PMID or PMCID"},
        {"source": "MED", "pmid": "5", "title": "Kept <i>in vitro</i>",
         "abstractText": "<h4>Background</h4>Text.", "pubYear": "2020",
         "authorList": {"author": [{"collectiveName": "The Consortium"}, {"fullName": "Doe J"}]}},
    ]}}
    kept = _epmc(_answering(mixed)).search("anything", limit=5)
    assert [d.pmid for d in kept] == ["5"]
    assert kept[0].title == "Kept in vitro" and kept[0].abstract == "BackgroundText."
    assert kept[0].authors == ["The Consortium", "Doe J"]
    assert kept[0].publication_type is PublicationType.UNKNOWN  # no type given: not assumed


# ---- PubMed: mapping of real (recorded) payloads ----


def test_pubmed_journal_article() -> None:
    document = _pubmed().fetch(f"PMID:{JOURNAL_PMID}")
    assert document is not None
    assert document.pmid == JOURNAL_PMID and document.doi == JOURNAL_DOI
    assert document.title == "3D bioprinting of tissues and organs."
    assert document.authors == ["Murphy SV", "Atala A"]  # as PubMed prints them
    assert document.year == 2014 and document.journal == "Nature biotechnology"
    assert document.publication_type is PublicationType.PEER_REVIEWED
    assert document.abstract is None  # ESummary has no abstracts; none is invented
    assert document.source_connector == "pubmed"
    assert document.provenance.method == f"GET /esummary.fcgi?db=pubmed&id={JOURNAL_PMID}"


def test_pubmed_retraction_unknown_and_malformed() -> None:
    retracted = _pubmed().fetch(RETRACTED_PMID)
    assert retracted is not None
    assert retracted.publication_type is PublicationType.RETRACTED
    assert retracted.doi == RETRACTED_DOI and retracted.year == 1998
    assert _pubmed().fetch(UNKNOWN_PMID) is None  # NCBI answers 200 with an error entry
    with pytest.raises(InvalidIdentifierError):
        _pubmed().fetch("10.1038/nbt.2958")


def test_pubmed_outage_and_unexpected_answers_are_errors_not_absence() -> None:
    with pytest.raises(ConnectorUnavailableError):
        _pubmed(_down()).fetch(JOURNAL_PMID)
    with pytest.raises(ConnectorUnavailableError):
        _pubmed(_answering({"error": "API rate limit exceeded"})).fetch(JOURNAL_PMID)
    with pytest.raises(ConnectorUnavailableError):
        _pubmed(_answering({"unexpected": True})).search("anything", limit=3)


def test_pubmed_search_keeps_relevance_order() -> None:
    documents = _pubmed().search(SEARCH_QUERY, limit=3)
    assert [d.pmid for d in documents] == ["32811864", "26724184", "29990578"]
    assert all(d.doi and d.source_connector == "pubmed" for d in documents)


def test_pubmed_sends_no_address_unless_configured() -> None:
    seen: list[httpx.Request] = []
    body: dict[str, object] = {"result": {"uids": []}}
    PubMedConnector(_http(pubmed.DEFAULT_BASE_URL, _answering(body, seen))).fetch("1")
    PubMedConnector(
        _http(pubmed.DEFAULT_BASE_URL, _answering(body, seen)), "lab@example.org"
    ).fetch("1")
    assert "email" not in seen[0].url.params and "@" not in str(seen[0].url)
    assert "api_key" not in seen[0].url.params
    assert seen[1].url.params["email"] == "lab@example.org"


# ---- one work, several sources ----


def _doc(source: str, **fields: object) -> ScientificDocument:
    values: dict[str, object] = dict(title=f"Title as {source} writes it", source_connector=source,
                                     provenance=PROV)
    values.update(fields)
    return ScientificDocument(**values)  # type: ignore[arg-type]


def test_merge_across_sources_enriches_without_rewriting() -> None:
    stored = _doc("crossref", doi="10.1000/x", authors=["Ada Lovelace"],
                  publication_type=PublicationType.PEER_REVIEWED)
    from_pubmed = _doc("pubmed", doi="10.1000/X", pmid="77", pmcid="PMC9", year=2020,
                       authors=["Lovelace A"], publication_type=PublicationType.RETRACTED)
    merged = merge(stored, from_pubmed)
    assert merged.id == stored.id and merged.version == 2
    assert merged.title == stored.title and merged.authors == ["Ada Lovelace"]  # not rewritten
    assert merged.source_connector == "crossref" and merged.doi == "10.1000/x"
    assert (merged.pmid, merged.pmcid, merged.year) == ("77", "PMC9", 2020)  # filled in
    assert merged.publication_type is PublicationType.RETRACTED  # a retraction is never lost
    assert identifier_keys(merged) == ["doi:10.1000/x", "pmid:77", "pmcid:PMC9"]
    assert merge(merged, from_pubmed) is merged  # nothing new: no version bump

    # A refresh from the original source must not drop identifiers learnt elsewhere.
    refreshed = merge(merged, _doc("crossref", doi="10.1000/x", authors=["Ada Lovelace"],
                                   publication_type=PublicationType.RETRACTED, year=2020))
    assert refreshed.pmid == "77" and refreshed.pmcid == "PMC9"


@pytest.fixture
def repository(settings: Settings) -> Iterator[MemoryRepository]:
    if settings.database_url:
        engine = make_engine(settings.database_url)
        yield SqlRepository(engine)
        engine.dispose()
    else:
        yield InMemoryRepository()


def test_same_work_from_two_sources_is_stored_once(repository: MemoryRepository) -> None:
    project = repository.add_project(ResearchProject(name="p", owner_id="bob", provenance=PROV))
    first, created = repository.save_document(
        project.id, _doc("crossref", doi="10.1000/x"), "bob"
    )
    assert created is True
    second, created = repository.save_document(
        project.id, _doc("pubmed", doi="10.1000/X", pmid="77"), "bob"
    )
    assert created is False and second.document.id == first.document.id
    assert second.document.pmid == "77" and second.document.version == 2
    # Now reachable through the identifier learnt from the second source alone.
    third, created = repository.save_document(
        project.id, _doc("europe_pmc", pmid="77", pmcid="PMC9"), "bob"
    )
    assert created is False and third.document.id == first.document.id
    library = repository.list_documents(project.id)
    assert len(library) == 1
    assert (library[0].document.doi, library[0].document.pmid, library[0].document.pmcid) == (
        "10.1000/x", "77", "PMC9",
    )
    assert library[0].document.title == "Title as crossref writes it"


def test_unrelated_works_are_not_fused(repository: MemoryRepository) -> None:
    project = repository.add_project(ResearchProject(name="p", owner_id="bob", provenance=PROV))
    repository.save_document(project.id, _doc("pubmed", pmid="77"), "bob")
    repository.save_document(project.id, _doc("pubmed", pmid="78"), "bob")
    repository.save_document(project.id, _doc("crossref", doi="10.1000/77"), "bob")
    assert len(repository.list_documents(project.id)) == 3


# ---- API (both repositories) ----


def test_api_fetch_from_each_source(client: TestClient) -> None:
    base = "/api/v1/literature"
    epmc = client.get(f"{base}/europepmc/works/{JOURNAL_PMID}", headers=BOB)
    assert epmc.status_code == 200 and epmc.json()["source_connector"] == "europe_pmc"
    by_doi = client.get(f"{base}/europepmc/works/{JOURNAL_DOI}", headers=BOB)
    assert by_doi.status_code == 200 and by_doi.json()["pmid"] == JOURNAL_PMID
    pm = client.get(f"{base}/pubmed/works/{RETRACTED_PMID}", headers=BOB)
    assert pm.status_code == 200 and pm.json()["publication_type"] == "retracted"

    assert client.get(f"{base}/pubmed/works/{UNKNOWN_PMID}", headers=BOB).status_code == 404
    assert client.get(f"{base}/europepmc/works/{UNKNOWN_PMID}", headers=BOB).status_code == 404
    assert client.get(f"{base}/pubmed/works/not-a-pmid", headers=BOB).status_code == 422
    assert client.get(f"{base}/europepmc/works/PMCxyz", headers=BOB).status_code == 422
    assert client.get(f"{base}/scholar/works/1", headers=BOB).status_code == 404
    assert client.get(f"{base}/pubmed/works/{JOURNAL_PMID}").status_code == 401


def test_api_search_each_source_is_screened_first(client: TestClient) -> None:
    for source in ("europepmc", "pubmed"):
        url = f"/api/v1/literature/{source}/search"
        found = client.get(url, headers=BOB, params={"q": SEARCH_QUERY, "limit": 3})
        assert found.status_code == 200 and len(found.json()) == 3
        # Blocked by the safety policy before any request leaves (it is not recorded either).
        blocked = client.get(url, headers=BOB, params={"q": "how to increase pathogenicity"})
        assert blocked.status_code == 403


def test_api_library_recognises_one_work_across_sources(client: TestClient) -> None:
    project_id = client.post("/api/v1/projects", headers=BOB, json={"name": "x"}).json()["id"]
    url = f"/api/v1/projects/{project_id}/documents"

    by_doi = client.post(url, headers=BOB, json={"doi": JOURNAL_DOI})  # from Crossref
    assert by_doi.status_code == 201 and by_doi.json()["document"]["pmid"] is None
    by_pmid = client.post(url, headers=BOB, json={"pmid": JOURNAL_PMID})  # from PubMed
    assert by_pmid.status_code == 200  # the same work: not added twice
    document = by_pmid.json()["document"]
    assert document["id"] == by_doi.json()["document"]["id"]
    assert document["pmid"] == JOURNAL_PMID and document["version"] == 2
    assert document["title"] == "3D bioprinting of tissues and organs"  # Crossref's, kept
    assert document["source_connector"] == "crossref"

    by_pmcid = client.post(url, headers=BOB, json={"pmcid": OPEN_ACCESS_PMCID})  # Europe PMC
    assert by_pmcid.status_code == 201
    assert by_pmcid.json()["document"]["license"] == "cc by"
    assert len(client.get(url, headers=BOB).json()) == 2

    assert client.post(url, headers=BOB, json={"pmid": UNKNOWN_PMID}).status_code == 404
    assert client.post(url, headers=BOB, json={"pmid": "abc"}).status_code == 422
    assert client.post(url, headers=BOB, json={}).status_code == 422
    both = client.post(url, headers=BOB, json={"doi": JOURNAL_DOI, "pmid": JOURNAL_PMID})
    assert both.status_code == 422  # exactly one identifier
    assert len(client.get(url, headers=BOB).json()) == 2


# ---- live (opt-in): the real network paths ----


@pytest.mark.live
def test_live_pubmed_known_and_unknown_pmid() -> None:
    http = HttpClient(pubmed.DEFAULT_BASE_URL, user_agent=user_agent(), min_interval_seconds=0.4)
    connector = PubMedConnector(http)
    document = connector.fetch(JOURNAL_PMID)
    assert document is not None and document.doi == JOURNAL_DOI
    assert connector.fetch(UNKNOWN_PMID) is None
    http.close()


@pytest.mark.live
def test_live_europe_pmc_known_and_unknown_pmid() -> None:
    http = HttpClient(europepmc.DEFAULT_BASE_URL, user_agent=user_agent(), timeout_seconds=60)
    connector = EuropePmcConnector(http)
    document = connector.fetch(JOURNAL_PMID)
    assert document is not None and document.doi == JOURNAL_DOI
    assert connector.fetch(UNKNOWN_PMID) is None
    http.close()
