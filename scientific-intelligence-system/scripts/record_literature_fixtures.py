"""Record real Europe PMC and PubMed responses as test fixtures (makes live network calls).

Usage:  python scripts/record_literature_fixtures.py

The connectors themselves issue the requests through a recording transport, so each
fixture stores exactly the request the connector makes (path + query parameters) and the
service's actual answer at recording time. Bulky fields the connectors do not read
(abstracts, MeSH, reference lists, affiliations) are dropped; nothing is edited by hand.
"""

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import httpx
from defusedxml.ElementTree import fromstring

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from sis.connectors import europepmc, pubmed  # noqa: E402
from sis.connectors.crossref import user_agent  # noqa: E402
from sis.connectors.http import ConnectorUnavailableError, HttpClient  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
EPMC_KEEP = ("id", "source", "pmid", "pmcid", "doi", "title", "authorString", "journalInfo",
             "pubYear", "pubTypeList", "isOpenAccess", "inEPMC", "license", "bookOrReportDetails",
             "firstPublicationDate")
PUBMED_DROP = ("references", "history", "attributes", "sorttitle", "sortfirstauthor")

JOURNAL_PMID = "25093879"      # Murphy & Atala 2014, also in the Crossref fixtures
RETRACTED_PMID = "9500320"     # retracted Lancet 1998 article, also in the Crossref fixtures
UNKNOWN_PMID = "999999999"
JOURNAL_DOI = "10.1038/nbt.2958"
SEARCH_QUERY = "3D bioprinting of tissues and organs"
FULL_TEXT_SECTIONS = 2  # top-level body sections kept in the full-text fixture


class Recorder(httpx.BaseTransport):
    def __init__(self) -> None:
        self._inner = httpx.HTTPTransport()
        self.last: dict[str, Any] = {}
        self.last_path = ""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self._inner.handle_request(request)
        response.read()
        self.last_path = request.url.path
        if "json" not in response.headers.get("content-type", ""):
            return response
        self.last = {
            "path": request.url.path,
            "params": dict(request.url.params),
            "status": response.status_code,
            "body": response.json() if response.status_code == 200 else None,
        }
        return response


def trim_epmc(body: dict[str, Any]) -> dict[str, Any]:
    for index, result in enumerate(body.get("resultList", {}).get("result", [])):
        slim = {key: result[key] for key in EPMC_KEEP if key in result}
        authors = (result.get("authorList") or {}).get("author") or []
        slim["authorList"] = {"author": [
            {k: a[k] for k in ("fullName", "firstName", "lastName", "collectiveName") if k in a}
            for a in authors
        ]}
        body["resultList"]["result"][index] = slim
    return body


def trim_pubmed(body: dict[str, Any]) -> dict[str, Any]:
    for key, record in (body.get("result") or {}).items():
        if isinstance(record, dict):
            body["result"][key] = {k: v for k, v in record.items() if k not in PUBMED_DROP}
    (body.get("esearchresult") or {}).pop("translationset", None)
    return body


def save(folder: str, name: str, recorder: Recorder, trim: Any) -> None:
    record = dict(recorder.last)
    if record["body"] is not None:
        record["body"] = trim(record["body"])
    target = FIXTURES / folder
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{name}.json").write_text(
        json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def trim_full_text(xml: str) -> str:
    """Keep the front matter and the first body sections; drop the rest of the body, the
    back matter (references) and the author list. Done by code, never by hand."""
    root = fromstring(xml)
    for child in list(root):
        if child.tag not in ("front", "body"):
            root.remove(child)
    body = root.find("body")
    if body is not None:
        for extra in list(body)[FULL_TEXT_SECTIONS:]:
            body.remove(extra)
    meta = root.find("front/article-meta")
    if meta is not None:
        for child in list(meta):
            if child.tag in ("contrib-group", "aff", "author-notes", "custom-meta-group"):
                meta.remove(child)
    return ET.tostring(root, encoding="unicode")


def recorded(folder: str, name: str) -> bool:
    return (FIXTURES / folder / f"{name}.json").exists()


def main() -> int:
    """Resumable: fixtures already on disk are kept (delete a file to re-record it), and a
    source outage skips that fixture instead of aborting. Re-run until nothing is missing."""
    summary: dict[str, Any] = {}

    recorder = Recorder()
    http = HttpClient(europepmc.DEFAULT_BASE_URL, user_agent=user_agent(), timeout_seconds=90,
                      cache_ttl_seconds=0, transport=recorder)
    epmc = europepmc.EuropePmcConnector(http)

    def epmc_fetch(name: str, identifier: str) -> None:
        document = epmc.fetch(identifier)
        save("europepmc", name, recorder, trim_epmc)
        summary[f"europepmc/{name}"] = document and {
            "title": document.title, "doi": document.doi, "pmid": document.pmid,
            "pmcid": document.pmcid, "type": document.publication_type, "year": document.year,
            "journal": document.journal, "license": document.license,
        }

    def epmc_discover(name: str, query: str) -> None:
        found = epmc.search(query, limit=1)
        if found:
            epmc_fetch(name, found[0].pmcid or found[0].doi or "")
        else:
            summary[f"europepmc/{name}"] = "nothing found; fixture not written"

    def epmc_full_text() -> None:
        """Full text of the open-access article recorded above (its licence is CC BY)."""
        record = json.loads((FIXTURES / "europepmc" / "open_access.json").read_text("utf-8"))
        result = record["body"]["resultList"]["result"][0]
        pmcid = result["pmcid"]
        xml = trim_full_text(epmc.full_text_xml(pmcid))
        (FIXTURES / "europepmc" / "fulltext.xml").write_text(xml, encoding="utf-8")
        (FIXTURES / "europepmc" / "fulltext.json").write_text(json.dumps({
            "path": recorder.last_path, "pmcid": pmcid, "doi": result.get("doi"),
            "title": result.get("title"), "authors": result.get("authorString"),
            "licence": result.get("license"),
            "note": "fulltext.xml is an excerpt (front matter and first body sections) of "
                    "this open-access article, reproduced under its licence.",
        }, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        summary["europepmc/fulltext"] = {"pmcid": pmcid, "characters": len(xml)}

    def epmc_search() -> None:
        documents = epmc.search(SEARCH_QUERY, limit=3)
        save("europepmc", "search", recorder, trim_epmc)
        summary["europepmc/search"] = [(d.pmid, d.doi, d.title) for d in documents]

    steps = {
        "journal_by_pmid": lambda: epmc_fetch("journal_by_pmid", JOURNAL_PMID),
        "journal_by_doi": lambda: epmc_fetch("journal_by_doi", JOURNAL_DOI),
        "retracted_by_pmid": lambda: epmc_fetch("retracted_by_pmid", RETRACTED_PMID),
        "unknown_pmid": lambda: epmc_fetch("unknown_pmid", UNKNOWN_PMID),
        # A preprint and an open-access PMC article, discovered live rather than assumed.
        "preprint": lambda: epmc_discover("preprint", "bioprinting hydrogel AND SRC:PPR"),
        "open_access": lambda: epmc_discover("open_access", "bioprinting AND OPEN_ACCESS:y"),
        "search": epmc_search,
        "fulltext": epmc_full_text,
    }
    for name, step in steps.items():
        if recorded("europepmc", name):
            summary[f"europepmc/{name}"] = "kept (already recorded)"
            continue
        try:
            step()
        except ConnectorUnavailableError as exc:
            summary[f"europepmc/{name}"] = f"NOT RECORDED: {exc}"
    europepmc_requests = http.requests_sent
    http.close()

    recorder = Recorder()
    http = HttpClient(pubmed.DEFAULT_BASE_URL, user_agent=user_agent(), timeout_seconds=60,
                      min_interval_seconds=0.5, cache_ttl_seconds=0, transport=recorder)
    pm = pubmed.PubMedConnector(http)
    for name, pmid in (("journal", JOURNAL_PMID), ("retracted", RETRACTED_PMID),
                       ("unknown", UNKNOWN_PMID)):
        if recorded("pubmed", name):
            summary[f"pubmed/{name}"] = "kept (already recorded)"
            continue
        try:
            document = pm.fetch(pmid)
        except ConnectorUnavailableError as exc:
            summary[f"pubmed/{name}"] = f"NOT RECORDED: {exc}"
            continue
        save("pubmed", name, recorder, trim_pubmed)
        summary[f"pubmed/{name}"] = document and {
            "title": document.title, "doi": document.doi, "pmcid": document.pmcid,
            "type": document.publication_type, "year": document.year,
            "journal": document.journal, "authors": document.authors[:2],
        }

    # Search is two requests (ESearch, then ESummary of the ids); record both.
    if recorded("pubmed", "search_ids") and recorded("pubmed", "search_summaries"):
        summary["pubmed/search"] = "kept (already recorded)"
    else:
        try:
            http.get_json("/esearch.fcgi", {"db": "pubmed", "retmode": "json",
                                            "tool": pubmed.TOOL_NAME, "term": SEARCH_QUERY,
                                            "retmax": 3, "sort": "relevance"})
            save("pubmed", "search_ids", recorder, trim_pubmed)
            documents = pm.search(SEARCH_QUERY, limit=3)
            save("pubmed", "search_summaries", recorder, trim_pubmed)
            summary["pubmed/search"] = [(d.pmid, d.doi, d.title) for d in documents]
        except ConnectorUnavailableError as exc:
            summary["pubmed/search"] = f"NOT RECORDED: {exc}"

    print(json.dumps(summary, indent=1, ensure_ascii=False, default=str))
    print(f"network requests sent: europepmc={europepmc_requests} pubmed={http.requests_sent}")
    http.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
