"""Measure the sparse retriever on the labelled smoke set, for both repositories.

Usage:  python scripts/evaluate_retrieval.py

Offline (the corpus is a recorded fixture). The PostgreSQL run uses the TEST database
(SIS_TEST_DATABASE_URL) and empties its tables first. Copy the printed table into
docs/evaluation/RETRIEVAL_BASELINE.md when it changes; do not edit numbers by hand.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from sqlalchemy import make_url, text  # noqa: E402
from tests.retrieval_eval import P_AT, QUERY_SET, R_AT, evaluate  # noqa: E402

from sis.core.config import Settings  # noqa: E402
from sis.repositories.database import make_engine, upgrade  # noqa: E402
from sis.repositories.memory import InMemoryRepository  # noqa: E402
from sis.repositories.sql import SqlRepository  # noqa: E402


def main() -> int:
    results = {"memory (BM25)": evaluate(InMemoryRepository())}
    url = Settings().test_database_url
    if url and (make_url(url).database or "").endswith("_test"):
        upgrade(url)
        engine = make_engine(url)
        with engine.begin() as connection:
            connection.execute(text(
                "TRUNCATE document_fragments, project_documents, document_identifiers, "
                "documents, project_members, projects"
            ))
        results["postgresql (full-text search)"] = evaluate(SqlRepository(engine))
        engine.dispose()
    else:
        print("SIS_TEST_DATABASE_URL not configured: PostgreSQL NOT evaluated")

    print(f"query set: {QUERY_SET['name']}")
    for name, result in results.items():
        print(f"\n## {name}: {result['queries']} queries over {result['fragments']} fragments")
        print(f"| query | relevant | returned | P@{P_AT} | R@{R_AT} | RR |")
        print("|---|---|---|---|---|---|")
        for row in result["rows"]:
            cells = [row[f"precision@{P_AT}"], row[f"recall@{R_AT}"], row["reciprocal_rank"]]
            shown = ["–" if c is None else f"{c:.2f}" for c in cells]
            print(f"| {row['id']} | {row['relevant']} | {row['returned']} | "
                  + " | ".join(shown) + " |")
        print(json.dumps({k: v for k, v in result.items() if k != "rows"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
