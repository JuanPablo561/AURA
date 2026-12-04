"""Sparse (lexical) retrieval over the ingested full text of ONE project's library.

Scope, stated plainly:
- Lexical only: it finds fragments that share words with the query. Synonyms,
  paraphrases and other languages are missed (no embeddings; dense retrieval is pending).
- Only fragments of documents whose open-access full text was ingested are searched;
  documents held as metadata only contribute nothing.
- The score is a lexical rank in [0, 1): useful to order results of one query, not a
  probability, not a measure of scientific quality, not comparable across queries.
- An empty result means "no matching text in what was ingested", never "no evidence
  exists".

Also here: the standard ranking metrics used to evaluate retrieval (deterministic).
"""

from collections.abc import Sequence

from sis.contracts import ScientificDocument, ScientificEvidence
from sis.interfaces import MemoryRepository, RetrievalEngine

RETRIEVER_ID = "sparse-lexical-v1"


class LibrarySparseRetrieval(RetrievalEngine):
    def __init__(self, repository: MemoryRepository) -> None:
        self._repository = repository

    def index(self, project_id: str, documents: Sequence[ScientificDocument]) -> int:
        """Nothing to build: fragments are indexed when a document is ingested. Returns
        how many fragments of the given documents are searchable."""
        return sum(self._repository.count_fragments(document.id) for document in documents)

    def retrieve(self, project_id: str, query: str, *, k: int) -> list[ScientificEvidence]:
        """Up to ``k`` fragments from this project's library, best first, each with
        ``relevance_score`` set. Callers check project access first."""
        return self._repository.search_fragments(project_id, query, limit=k)


def precision_at_k(ranked: Sequence[str], relevant: set[str], k: int) -> float | None:
    """Fraction of the first k results that are relevant. None when nothing was returned
    (precision is undefined, not zero)."""
    top = list(ranked[:k])
    return sum(1 for item in top if item in relevant) / len(top) if top else None


def recall_at_k(ranked: Sequence[str], relevant: set[str], k: int) -> float | None:
    """Fraction of the relevant items found in the first k results. None when there is
    nothing relevant to find."""
    if not relevant:
        return None
    return len(set(ranked[:k]) & relevant) / len(relevant)


def reciprocal_rank(ranked: Sequence[str], relevant: set[str]) -> float:
    for position, item in enumerate(ranked, start=1):
        if item in relevant:
            return 1 / position
    return 0.0
