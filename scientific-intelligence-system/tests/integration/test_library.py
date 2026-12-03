"""Project libraries. Every test here runs against BOTH repositories (in-memory and real
PostgreSQL) through the parametrised fixtures; Crossref answers are replayed recordings."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sis.api.app import create_app
from sis.contracts import (
    Provenance,
    PublicationType,
    ResearchProject,
    ScientificDocument,
)
from sis.core.config import Settings
from sis.interfaces import MemoryRepository
from sis.repositories.database import make_engine
from sis.repositories.documents import identifier_key, merge
from sis.repositories.memory import InMemoryRepository
from sis.repositories.sql import SqlRepository
from tests.conftest import ADMIN, BOB, CAROL, make_settings
from tests.crossref_replay import (
    JOURNAL_DOI,
    PREPRINT_DOI,
    RETRACTED_DOI,
    UNKNOWN_DOI,
    replay_transport,
)

PROV = Provenance(source="test", created_by="tester")


def _doc(doi: str = "10.1000/Example.1", **extra: object) -> ScientificDocument:
    values: dict[str, object] = dict(
        title="A study", authors=["Ada Lovelace"], year=2020, journal="J. Tests", doi=doi,
        source_connector="test", publication_type=PublicationType.PEER_REVIEWED, provenance=PROV,
    )
    values.update(extra)
    return ScientificDocument(**values)  # type: ignore[arg-type]


@pytest.fixture
def repository(settings: Settings) -> Iterator[MemoryRepository]:
    """The port under test, backed by memory or PostgreSQL depending on the parameter."""
    if settings.database_url:
        engine = make_engine(settings.database_url)
        yield SqlRepository(engine)
        engine.dispose()
    else:
        yield InMemoryRepository()


def _project(repository: MemoryRepository, owner: str = "bob") -> ResearchProject:
    return repository.add_project(ResearchProject(name="p", owner_id=owner, provenance=PROV))


# ---- deduplication rules (pure) ----


def test_identifier_key_prefers_doi_and_ignores_case() -> None:
    assert identifier_key(_doc("10.1000/ABC")) == identifier_key(_doc("10.1000/abc"))
    assert identifier_key(_doc(doi=None, pmid="123")) == "pmid:123"  # type: ignore[arg-type]


def test_merge_keeps_identity_and_versions_only_real_changes() -> None:
    stored = _doc()
    same_again = _doc()  # new retrieval, identical metadata, different id and timestamps
    assert merge(stored, same_again) is stored
    retracted = _doc(publication_type=PublicationType.RETRACTED)
    merged = merge(stored, retracted)
    assert merged.id == stored.id and merged.created_at == stored.created_at
    assert merged.version == stored.version + 1
    assert merged.publication_type is PublicationType.RETRACTED


# ---- repository port, both backends ----


def test_saving_the_same_work_twice_yields_one_document(repository: MemoryRepository) -> None:
    project = _project(repository)
    first, created_first = repository.save_document(project.id, _doc("10.1000/Example.1"), "bob")
    second, created_second = repository.save_document(project.id, _doc("10.1000/EXAMPLE.1"), "bob")
    assert created_first is True and created_second is False
    assert second.document.id == first.document.id
    assert second.added_at == first.added_at
    library = repository.list_documents(project.id)
    assert len(library) == 1 and library[0].document == first.document


def test_document_round_trips_without_loss(repository: MemoryRepository) -> None:
    project = _project(repository)
    document = _doc(abstract="Reología: η, γ̇, τ₀", license="https://example.org/cc-by",
                    authors=["Zoë Å", "李 雷"])
    repository.save_document(project.id, document, "bob")
    assert repository.list_documents(project.id)[0].document == document


def test_one_work_is_shared_but_libraries_are_separate(repository: MemoryRepository) -> None:
    bobs, carols = _project(repository, "bob"), _project(repository, "carol")
    in_bobs, _ = repository.save_document(bobs.id, _doc(), "bob")
    assert repository.list_documents(carols.id) == []  # invisible until Carol saves it herself
    in_carols, created = repository.save_document(carols.id, _doc(), "carol")
    assert created is True
    assert in_carols.document.id == in_bobs.document.id  # one stored work, two libraries
    assert in_carols.added_by == "carol" and in_bobs.added_by == "bob"

    assert repository.remove_document(bobs.id, in_bobs.document.id) is True
    assert repository.list_documents(bobs.id) == []
    assert len(repository.list_documents(carols.id)) == 1  # Carol's copy is untouched
    assert repository.remove_document(bobs.id, in_bobs.document.id) is False


def test_newer_metadata_refreshes_the_stored_document(repository: MemoryRepository) -> None:
    """E.g. a retraction notice appears between two retrievals of the same DOI."""
    project = _project(repository)
    original, _ = repository.save_document(project.id, _doc(), "bob")
    refreshed, created = repository.save_document(
        project.id, _doc(publication_type=PublicationType.RETRACTED), "bob"
    )
    assert created is False
    assert refreshed.document.id == original.document.id
    assert refreshed.document.version == original.document.version + 1
    stored = repository.list_documents(project.id)[0].document
    assert stored.publication_type is PublicationType.RETRACTED and stored.version == 2


def test_library_keeps_insertion_order(repository: MemoryRepository) -> None:
    project = _project(repository)
    for doi in ("10.1000/c", "10.1000/a", "10.1000/b"):
        repository.save_document(project.id, _doc(doi), "bob")
    assert [e.document.doi for e in repository.list_documents(project.id)] == [
        "10.1000/c", "10.1000/a", "10.1000/b",
    ]


def test_saving_into_a_missing_project_is_rejected(repository: MemoryRepository) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        repository.save_document("0" * 32, _doc(), "bob")


# ---- API, both backends ----


def _new_project(client: TestClient, headers: dict[str, str]) -> str:
    return str(client.post("/api/v1/projects", headers=headers, json={"name": "lib"}).json()["id"])


def test_api_save_list_and_remove(client: TestClient) -> None:
    project_id = _new_project(client, BOB)
    url = f"/api/v1/projects/{project_id}/documents"

    added = client.post(url, headers=BOB, json={"doi": f"https://doi.org/{JOURNAL_DOI}"})
    assert added.status_code == 201
    entry = added.json()
    assert entry["added_by"] == "bob" and entry["project_id"] == project_id
    assert entry["document"]["title"] == "3D bioprinting of tissues and organs"
    assert entry["document"]["provenance"]["source"] == "crossref"

    again = client.post(url, headers=BOB, json={"doi": JOURNAL_DOI.upper()})
    assert again.status_code == 200  # already in the library: not duplicated
    assert again.json()["document"]["id"] == entry["document"]["id"]

    assert client.post(url, headers=BOB, json={"doi": RETRACTED_DOI}).status_code == 201
    assert client.post(url, headers=BOB, json={"doi": PREPRINT_DOI}).status_code == 201
    listed = client.get(url, headers=BOB).json()
    assert [e["document"]["publication_type"] for e in listed] == [
        "peer_reviewed", "retracted", "preprint",
    ]

    document_id = entry["document"]["id"]
    assert client.delete(f"{url}/{document_id}", headers=BOB).status_code == 204
    assert client.delete(f"{url}/{document_id}", headers=BOB).status_code == 404
    assert len(client.get(url, headers=BOB).json()) == 2


def test_api_nothing_is_saved_for_unknown_or_malformed_dois(client: TestClient) -> None:
    url = f"/api/v1/projects/{_new_project(client, BOB)}/documents"
    assert client.post(url, headers=BOB, json={"doi": UNKNOWN_DOI}).status_code == 404
    assert client.post(url, headers=BOB, json={"doi": "not-a-doi"}).status_code == 422
    # A client cannot inject its own bibliographic record alongside the DOI.
    forged = client.post(url, headers=BOB, json={"doi": JOURNAL_DOI, "title": "Forged title"})
    assert forged.status_code == 422
    assert client.get(url, headers=BOB).json() == []


def test_api_library_is_isolated_between_users(client: TestClient) -> None:
    project_id = _new_project(client, BOB)
    url = f"/api/v1/projects/{project_id}/documents"
    document_id = client.post(url, headers=BOB, json={"doi": JOURNAL_DOI}).json()["document"]["id"]

    # Carol cannot read, add to, or remove from Bob's library; all look like "no such project".
    assert client.get(url, headers=CAROL).status_code == 404
    assert client.post(url, headers=CAROL, json={"doi": PREPRINT_DOI}).status_code == 404
    assert client.delete(f"{url}/{document_id}", headers=CAROL).status_code == 404
    assert client.get(url).status_code == 401
    assert len(client.get(url, headers=BOB).json()) == 1

    events = client.get("/api/v1/audit", headers=ADMIN).json()
    assert any(e["action"] == "library.add" and e["outcome"] == "success" for e in events)
    assert any(e["actor_id"] == "carol" and e["outcome"] == "denied" for e in events)


# ---- PostgreSQL only ----


def test_library_survives_a_restart(clean_db: str, tmp_path: Path) -> None:
    settings_a, settings_b = (make_settings(tmp_path / n, clean_db) for n in ("a", "b"))
    with TestClient(create_app(settings_a, http_transport=replay_transport())) as first:
        project_id = _new_project(first, BOB)
        url = f"/api/v1/projects/{project_id}/documents"
        saved = first.post(url, headers=BOB, json={"doi": JOURNAL_DOI}).json()
    with TestClient(create_app(settings_b, http_transport=replay_transport())) as second:
        assert second.get(url, headers=BOB).json() == [saved]
