"""Runs the labelled query set (tests/evaluation/retrieval_queries.json) against a
repository. Shared by the regression test and by scripts/evaluate_retrieval.py, so the
published numbers and the tested numbers come from the same code."""

import json
from pathlib import Path
from typing import Any

from sis.contracts import Provenance, ResearchProject, ScientificDocument, ScientificEvidence
from sis.interfaces import MemoryRepository
from sis.services.jats import parse_jats
from sis.services.retrieval import (
    LibrarySparseRetrieval,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)

ROOT = Path(__file__).resolve().parent
QUERY_SET = json.loads((ROOT / "evaluation" / "retrieval_queries.json").read_text("utf-8"))
P_AT, R_AT = 3, 5
_PROV = Provenance(source="evaluation", created_by="retrieval_eval")


def load_corpus(repository: MemoryRepository) -> tuple[str, list[ScientificEvidence]]:
    """Store the recorded article excerpt as one library document; returns the project id
    and its fragments."""
    project = repository.add_project(
        ResearchProject(name="retrieval evaluation", owner_id="evaluator", provenance=_PROV)
    )
    document = ScientificDocument(
        title="Recorded article excerpt", doi="10.3390/jfb17110543", source_connector="europe_pmc",
        provenance=_PROV,
    )
    entry, _ = repository.save_document(project.id, document, "evaluator")
    xml = (ROOT / "fixtures" / "europepmc" / "fulltext.xml").read_text(encoding="utf-8")
    fragments = [
        ScientificEvidence(
            id=f"{position:032d}", document_id=entry.document.id, identifier="10.3390/jfb17110543",
            excerpt=passage.text, location=passage.location, provenance=_PROV,
        )
        for position, passage in enumerate(parse_jats(xml).passages)
    ]
    repository.replace_fragments(entry.document.id, fragments)
    return project.id, fragments


def evaluate(repository: MemoryRepository) -> dict[str, Any]:
    project_id, fragments = load_corpus(repository)
    retrieval = LibrarySparseRetrieval(repository)
    rows: list[dict[str, Any]] = []
    for item in QUERY_SET["queries"]:
        prefix = item["relevant_location_prefix"]
        relevant = {f.id for f in fragments if prefix and f.location.startswith(prefix)}
        ranked = [f.id for f in retrieval.retrieve(project_id, item["query"], k=10)]
        rows.append({
            "id": item["id"], "relevant": len(relevant), "returned": len(ranked),
            f"precision@{P_AT}": precision_at_k(ranked, relevant, P_AT),
            f"recall@{R_AT}": recall_at_k(ranked, relevant, R_AT),
            "reciprocal_rank": reciprocal_rank(ranked, relevant) if relevant else None,
            "abstained": not ranked,
        })
    answerable = [row for row in rows if row["relevant"]]
    unanswerable = [row for row in rows if not row["relevant"]]

    def mean(key: str) -> float:
        return round(sum(row[key] or 0.0 for row in answerable) / len(answerable), 4)

    return {
        "fragments": len(fragments), "queries": len(rows), "rows": rows,
        f"mean_precision@{P_AT}": mean(f"precision@{P_AT}"),
        f"mean_recall@{R_AT}": mean(f"recall@{R_AT}"),
        "mean_reciprocal_rank": mean("reciprocal_rank"),
        "correct_abstentions": sum(1 for row in unanswerable if row["abstained"]),
        "unanswerable_queries": len(unanswerable),
    }
