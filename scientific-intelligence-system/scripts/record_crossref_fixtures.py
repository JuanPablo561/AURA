"""Record real Crossref responses as test fixtures (makes live network calls).

Usage:  python scripts/record_crossref_fixtures.py

Each fixture is the API's actual answer at recording time, trimmed of bulky fields
(reference lists, abstracts, funder/assertion blocks) that the connector does not read.
Nothing is edited by hand: tests assert against what Crossref really returned.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from sis.connectors.crossref import DEFAULT_BASE_URL, user_agent  # noqa: E402
from sis.connectors.http import HttpClient  # noqa: E402

TARGET = ROOT / "tests" / "fixtures" / "crossref"
SEARCH_ROWS = 15  # what the connector requests for limit=3 (limit * SEARCH_OVERFETCH)
DROP = ("reference", "abstract", "funder", "assertion", "link", "content-domain", "resource")

# name -> DOI. The last one is deliberately unregistered (Crossref's 10.5555 test prefix).
WORKS = {
    "journal_article": "10.1038/nbt.2958",
    "retracted_article": "10.1016/S0140-6736(97)11096-0",
    "unknown_doi": "10.5555/sis-fixture-this-doi-is-not-registered",
}


def trim(message: dict) -> dict:  # type: ignore[type-arg]
    return {key: value for key, value in message.items() if key not in DROP}


def main() -> int:
    TARGET.mkdir(parents=True, exist_ok=True)
    http = HttpClient(DEFAULT_BASE_URL, user_agent=user_agent(), cache_ttl_seconds=0)
    summary: dict[str, object] = {}

    for name, doi in WORKS.items():
        body = http.get_json(f"/works/{doi.lower()}")
        if body is not None:
            body["message"] = trim(body["message"])
        (TARGET / f"{name}.json").write_text(
            json.dumps({"doi": doi.lower(), "status": 404 if body is None else 200, "body": body},
                       indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        message = (body or {}).get("message", {})
        summary[name] = {
            "status": 404 if body is None else 200,
            "type": message.get("type"),
            "title": (message.get("title") or [None])[0],
            "updated-by": [u.get("type") for u in message.get("updated-by", [])],
        }

    # One preprint, discovered live rather than assumed.
    found = http.get_json("/works", {"filter": "type:posted-content", "rows": 1,
                                     "query.bibliographic": "bioprinting hydrogel"})
    item = trim(found["message"]["items"][0]) if found else {}
    (TARGET / "preprint.json").write_text(
        json.dumps({"doi": item.get("DOI", "").lower(), "status": 200,
                    "body": {"status": "ok", "message-type": "work", "message": item}},
                   indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    summary["preprint"] = {"doi": item.get("DOI"), "type": item.get("type"),
                           "subtype": item.get("subtype"),
                           "title": (item.get("title") or [None])[0]}

    search = http.get_json("/works", {"query.bibliographic": "3D bioprinting of tissues and organs",
                                      "rows": SEARCH_ROWS})
    if search:
        search["message"]["items"] = [trim(i) for i in search["message"]["items"]]
        search["message"].pop("facets", None)
    (TARGET / "search.json").write_text(
        json.dumps({"query": "3D bioprinting of tissues and organs", "rows": SEARCH_ROWS,
                    "body": search},
                   indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    summary["search"] = [(i.get("DOI"), (i.get("title") or [None])[0])
                         for i in (search or {}).get("message", {}).get("items", [])]

    print(json.dumps(summary, indent=1, ensure_ascii=False))
    print(f"network requests sent: {http.requests_sent}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
