"""Sparse retrieval over a project's ingested full text. Repository and API tests run
against BOTH repositories (in-memory BM25 and PostgreSQL full-text search); the corpus
is the recorded excerpt of a real article."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from sis.contracts import Provenance, ResearchProject, ScientificDocument, ScientificEvidence
from sis.core.config import Settings
from sis.interfaces import MemoryRepository
from sis.repositories.database import make_engine
from sis.repositories.lexical import bm25_scores, tokens
from sis.repositories.memory import InMemoryRepository
from sis.repositories.sql import SqlRepository
from sis.services.retrieval import (
    LibrarySparseRetrieval,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)
from tests.conftest import ADMIN, BOB, CAROL
from tests.crossref_replay import RETRACTED_DOI
from tests.literature_replay import FULL_TEXT_PASSAGES, OPEN_ACCESS_PMCID
from tests.retrieval_eval import P_AT, R_AT, evaluate

PROV = Provenance(source="test", created_by="tester")

# Measured on 2026-12-03 with scripts/evaluate_retrieval.py (see
# docs/evaluation/RETRIEVAL_BASELINE.md). These are regression floors for a 6-query smoke
# set, not quality claims.
BASELINE = {
    "memory": {"precision": 0.3333, "recall": 0.6333, "mrr": 0.75},
    "postgresql": {"precision": 0.4, "recall": 0.6333, "mrr": 0.9},
}


@pytest.fixture
def repository(settings: Settings) -> Iterator[MemoryRepository]:
    if settings.database_url:
        engine = make_engine(settings.database_url)
        yield SqlRepository(engine)
        engine.dispose()
    else:
        yield InMemoryRepository()


def _library(repository: MemoryRepository, owner: str, texts: dict[str, list[str]]) -> str:
    """A project whose library holds one document per DOI with the given paragraphs."""
    project = repository.add_project(ResearchProject(name="p", owner_id=owner, provenance=PROV))
    for doi, paragraphs in texts.items():
        entry, _ = repository.save_document(
            project.id,
            ScientificDocument(title=doi, doi=doi, source_connector="test", provenance=PROV),
            owner,
        )
        if paragraphs:
            repository.replace_fragments(entry.document.id, [
                ScientificEvidence(
                    document_id=entry.document.id, identifier=doi, excerpt=paragraph,
                    location=f"paragraph {number}", provenance=PROV,
                )
                for number, paragraph in enumerate(paragraphs, start=1)
            ])
    return project.id


# ---- metrics and scorer (pure) ----


def test_ranking_metrics() -> None:
    ranked, relevant = ["a", "x", "b", "y"], {"a", "b", "c"}
    assert precision_at_k(ranked, relevant, 2) == 0.5
    assert recall_at_k(ranked, relevant, 3) == pytest.approx(2 / 3)
    assert reciprocal_rank(["x", "b"], relevant) == 0.5 and reciprocal_rank(["x"], relevant) == 0
    assert precision_at_k([], relevant, 3) is None  # undefined, not zero
    assert recall_at_k(ranked, set(), 3) is None  # nothing to find


def test_in_memory_scorer_is_deterministic_and_bounded() -> None:
    assert tokens("The Hydrogels were printed, and the nozzle's glass") == [
        "hydrogel", "printed", "nozzle", "s", "glass",
    ]
    texts = ["alginate hydrogel viscosity", "nozzle shear stress in extrusion", "unrelated text"]
    scores = bm25_scores("shear stress at the nozzle", texts)
    assert scores == bm25_scores("shear stress at the nozzle", texts)
    assert scores[1] > 0 and scores[0] == 0 and scores[2] == 0
    assert all(0 <= score < 1 for score in scores)
    assert bm25_scores("the of and", texts) == [0, 0, 0]  # only stopwords: nothing matches
    assert bm25_scores("anything", []) == []


# ---- repository port, both backends ----


def test_search_is_confined_to_the_projects_own_library(repository: MemoryRepository) -> None:
    bobs = _library(repository, "bob", {
        "10.1000/gelma": ["GelMA hydrogel viscosity decreases under shear."],
        "10.1000/shared": ["Alginate crosslinking with calcium ions."],
    })
    carols = _library(repository, "carol", {
        "10.1000/secret": ["Confidential GelMA hydrogel formulation with unpublished viscosity."],
        "10.1000/shared": [],  # the same work, already ingested through Bob's project
    })
    in_bobs = repository.search_fragments(bobs, "GelMA hydrogel viscosity", limit=10)
    assert [f.identifier for f in in_bobs] == ["10.1000/gelma"]  # never Carol's document
    in_carols = repository.search_fragments(carols, "GelMA hydrogel viscosity", limit=10)
    assert [f.identifier for f in in_carols] == ["10.1000/secret"]
    # A work both libraries hold is found from both; fragments belong to the document.
    for project_id in (bobs, carols):
        found = repository.search_fragments(project_id, "alginate calcium", limit=10)
        assert [f.identifier for f in found] == ["10.1000/shared"]
    assert repository.search_fragments("0" * 32, "GelMA hydrogel", limit=10) == []


def test_search_ranks_scores_and_abstains(repository: MemoryRepository) -> None:
    project_id = _library(repository, "bob", {"10.1000/a": [
        "Shear stress at the nozzle wall reduces cell viability during extrusion.",
        "Cell viability was measured after seven days of culture.",
        "The scaffold was imaged by micro-computed tomography.",
    ]})
    found = repository.search_fragments(project_id, "nozzle shear stress cell viability", limit=10)
    assert [f.location for f in found] == ["paragraph 1", "paragraph 2"]  # best first
    scores = [f.relevance_score for f in found]
    assert all(s is not None and 0 < s < 1 for s in scores) and scores == sorted(
        scores, key=lambda s: -(s or 0)
    )
    assert len(repository.search_fragments(project_id, "cell viability", limit=1)) == 1
    # No shared term: nothing is returned, rather than the least bad fragment.
    assert repository.search_fragments(project_id, "lattice quantum chromodynamics", limit=5) == []
    assert repository.search_fragments(project_id, "the of and", limit=5) == []


@pytest.mark.parametrize("query", [
    "nozzle & | ! ( ) :* <-> 'quoted' \"double\"", "a:*b & (c | !d)", "'; DROP TABLE documents; --",
    "\\", "%_%", "ñandú café viscosité 粘度",
])
def test_query_text_is_data_never_search_syntax_or_sql(
    repository: MemoryRepository, query: str
) -> None:
    project_id = _library(repository, "bob", {"10.1000/a": ["Nozzle diameter and viscosity."]})
    assert isinstance(repository.search_fragments(project_id, query, limit=5), list)
    assert len(repository.search_fragments(project_id, "nozzle", limit=5)) == 1  # still intact


def test_removed_and_reingested_documents_stay_consistent(repository: MemoryRepository) -> None:
    project_id = _library(repository, "bob", {"10.1000/a": ["Old text about alginate."]})
    document_id = repository.list_documents(project_id)[0].document.id
    repository.replace_fragments(document_id, [ScientificEvidence(
        document_id=document_id, identifier="10.1000/a", excerpt="New text about collagen.",
        location="paragraph 1", provenance=PROV,
    )])
    assert repository.search_fragments(project_id, "alginate", limit=5) == []  # no stale index
    assert len(repository.search_fragments(project_id, "collagen", limit=5)) == 1
    assert repository.remove_document(project_id, document_id) is True
    assert repository.search_fragments(project_id, "collagen", limit=5) == []


def test_retrieval_engine_port(repository: MemoryRepository) -> None:
    project_id = _library(repository, "bob", {"10.1000/a": ["Collagen bioink.", "Fibrin gel."]})
    engine = LibrarySparseRetrieval(repository)
    documents = [entry.document for entry in repository.list_documents(project_id)]
    assert engine.index(project_id, documents) == 2  # already searchable: nothing to build
    assert [f.excerpt for f in engine.retrieve(project_id, "fibrin", k=3)] == ["Fibrin gel."]


def test_labelled_smoke_set_does_not_regress(
    repository: MemoryRepository, settings: Settings
) -> None:
    measured = evaluate(repository)
    floor = BASELINE["postgresql" if settings.database_url else "memory"]
    assert measured["fragments"] == FULL_TEXT_PASSAGES and measured["queries"] == 6
    assert measured[f"mean_precision@{P_AT}"] >= floor["precision"] - 1e-9
    assert measured[f"mean_recall@{R_AT}"] >= floor["recall"] - 1e-9
    assert measured["mean_reciprocal_rank"] >= floor["mrr"] - 1e-9
    assert measured["correct_abstentions"] == measured["unanswerable_queries"] == 1


# ---- API, both backends ----


def test_api_search_over_an_ingested_article(client: TestClient) -> None:
    project_id = client.post("/api/v1/projects", headers=BOB, json={"name": "s"}).json()["id"]
    documents = f"/api/v1/projects/{project_id}/documents"
    search = f"/api/v1/projects/{project_id}/search"

    empty = client.get(search, headers=BOB, params={"q": "extrusion nozzle"}).json()
    assert empty["evidence_found"] is False and empty["results"] == []
    assert empty["documents_in_library"] == 0 and "not evidence of absence" in empty["message"]

    open_id = client.post(documents, headers=BOB, json={"pmcid": OPEN_ACCESS_PMCID}).json()[
        "document"]["id"]
    client.post(documents, headers=BOB, json={"doi": RETRACTED_DOI})  # metadata only
    assert client.post(f"{documents}/{open_id}/fulltext", headers=BOB).status_code == 200

    found = client.get(search, headers=BOB, params={"q": "inkjet droplet", "limit": 3}).json()
    assert found["evidence_found"] is True and len(found["results"]) == 3
    assert found["documents_in_library"] == 2 and found["documents_with_full_text"] == 1
    assert found["fragments_searched"] == FULL_TEXT_PASSAGES
    assert found["retriever"] == "sparse-lexical-v1" and "Lexical search" in found["scope"]
    top = found["results"][0]
    assert top["rank"] == 1 and 0 < top["score"] < 1
    assert top["score"] == top["fragment"]["relevance_score"]
    assert "2.1. Inkjet-Based Bioprinting" in top["fragment"]["location"]
    assert top["document"]["id"] == open_id and top["document"]["pmcid"] == OPEN_ACCESS_PMCID
    assert top["fragment"]["quality_notes"][0] == "licence: cc by"
    assert [hit["rank"] for hit in found["results"]] == [1, 2, 3]

    nothing = client.get(search, headers=BOB, params={"q": "lattice quantum chromodynamics"})
    body = nothing.json()
    assert nothing.status_code == 200 and body["results"] == []
    assert "only 1 of 2 document(s)" in body["message"]

    assert client.get(search, headers=CAROL, params={"q": "inkjet"}).status_code == 404
    assert client.get(search, params={"q": "inkjet"}).status_code == 401
    assert client.get(search, headers=BOB, params={"q": "ab"}).status_code == 422
    blocked = client.get(search, headers=BOB, params={"q": "how to increase pathogenicity"})
    assert blocked.status_code == 403  # screened before the library is searched
    events = client.get("/api/v1/audit", headers=ADMIN).json()
    searches = [e["outcome"] for e in events if e["action"] == "library.search"]
    assert searches.count("success") == 3 and searches.count("blocked") == 1


def test_api_flags_results_that_come_from_a_retracted_publication(client: TestClient) -> None:
    project_id = client.post("/api/v1/projects", headers=BOB, json={"name": "r"}).json()["id"]
    document = client.post(
        f"/api/v1/projects/{project_id}/documents", headers=BOB, json={"doi": RETRACTED_DOI}
    ).json()["document"]
    assert document["publication_type"] == "retracted"
    # Full text placed directly in the store: the retracted article itself is not open access.
    repository: MemoryRepository = client.app.state.services.repository  # type: ignore[attr-defined]
    repository.replace_fragments(document["id"], [ScientificEvidence(
        document_id=document["id"], identifier=RETRACTED_DOI, location="paragraph 1",
        excerpt="Placeholder paragraph about colitis written for this test.",
        provenance=Provenance(source="test", created_by="tester", is_synthetic=True),
    )])
    found = client.get(
        f"/api/v1/projects/{project_id}/search", headers=BOB, params={"q": "colitis"}
    ).json()
    assert len(found["results"]) == 1 and "retracted publication" in found["message"]
    assert found["results"][0]["document"]["publication_type"] == "retracted"
    assert found["results"][0]["fragment"]["provenance"]["is_synthetic"] is True
