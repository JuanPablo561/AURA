"""PubMed connector (NCBI E-utilities, https://eutils.ncbi.nlm.nih.gov/entrez/eutils).

Uses ESearch and ESummary, the two E-utilities that answer in JSON. Consequences:
- No abstracts: ESummary does not return them (EFetch does, in XML; not implemented).
  ``abstract`` is therefore always None for documents from this connector.
- Author names come as PubMed prints them ("Murphy SV"), not as full names.
- Peer review is not recorded; see ``sis.connectors.pubtypes`` for the convention used.
- Retraction status relies on NLM's "Retracted Publication" type, which can lag behind
  the publisher's notice.
- PubMed covers biomedicine: absence is not proof that a work does not exist.

NCBI allows 3 requests per second without an API key; the client is throttled below
that. No API key and no e-mail address are sent unless a contact address is configured.
"""

import re
from typing import Any

from sis.connectors.http import ConnectorUnavailableError, HttpClient
from sis.connectors.identifiers import normalize_pmid, strip_markup
from sis.connectors.pubtypes import classify_nlm_types
from sis.contracts import Provenance, ScientificDocument
from sis.contracts.base import utcnow
from sis.interfaces import ScientificDataConnector

DEFAULT_BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
SOURCE = "pubmed"
TOOL_NAME = "ScientificIntelligenceSystem"
_YEAR = re.compile(r"^(\d{4})")


def _article_id(summary: dict[str, Any], id_type: str) -> str | None:
    for item in summary.get("articleids") or []:
        if isinstance(item, dict) and item.get("idtype") == id_type:
            value = item.get("value")
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _year(summary: dict[str, Any]) -> int | None:
    for field in ("pubdate", "epubdate", "sortpubdate"):
        match = _YEAR.match(str(summary.get(field) or ""))
        if match:
            return int(match.group(1))
    return None


def to_document(summary: dict[str, Any], method: str) -> ScientificDocument | None:
    """Map one ESummary record to the contract. None if NCBI reported an error for it
    (which is how ESummary answers for a PMID that does not exist)."""
    pmid = summary.get("uid")
    if "error" in summary or not isinstance(pmid, str) or not pmid:
        return None
    doi = _article_id(summary, "doi")
    pmcid = _article_id(summary, "pmc")
    authors = [
        a["name"].strip() for a in summary.get("authors") or []
        if isinstance(a, dict) and isinstance(a.get("name"), str) and a["name"].strip()
    ]
    journal = summary.get("fulljournalname") or summary.get("source")
    types = [t for t in summary.get("pubtype") or [] if isinstance(t, str)]
    return ScientificDocument(
        title=strip_markup(str(summary.get("title") or "")) or "(no title in the record)",
        authors=authors,
        year=_year(summary),
        journal=journal.strip() if isinstance(journal, str) and journal.strip() else None,
        doi=doi.lower() if doi else None,
        pmid=pmid,
        pmcid=pmcid.upper() if pmcid and pmcid.upper().startswith("PMC") else None,
        source_connector=SOURCE,
        publication_type=classify_nlm_types(types),
        abstract=None,
        provenance=Provenance(
            source=SOURCE, created_by="connector.pubmed", method=method, retrieved_at=utcnow()
        ),
    )


class PubMedConnector(ScientificDataConnector):
    def __init__(self, http: HttpClient, contact_email: str = "") -> None:
        self._http = http
        self._common: dict[str, str | int] = {"db": "pubmed", "retmode": "json", "tool": TOOL_NAME}
        if contact_email:  # NCBI asks for it; sent only if the operator configured one
            self._common["email"] = contact_email

    @property
    def source_name(self) -> str:
        return SOURCE

    def _summaries(self, pmids: list[str]) -> dict[str, dict[str, Any]]:
        body = self._http.get_json("/esummary.fcgi", {**self._common, "id": ",".join(pmids)})
        result = (body or {}).get("result")
        if not isinstance(result, dict):
            raise ConnectorUnavailableError("PubMed returned an unexpected ESummary answer")
        return {k: v for k, v in result.items() if k != "uids" and isinstance(v, dict)}

    def fetch(self, identifier: str) -> ScientificDocument | None:
        """Look up one PMID. None means PubMed has no such record. Raises
        InvalidIdentifierError for malformed input and ConnectorUnavailableError when
        NCBI cannot be reached. A record is never synthesised."""
        pmid = normalize_pmid(identifier)
        summary = self._summaries([pmid]).get(pmid)
        if summary is None:
            return None
        return to_document(summary, method=f"GET /esummary.fcgi?db=pubmed&id={pmid}")

    def search(self, query: str, *, limit: int) -> list[ScientificDocument]:
        body = self._http.get_json(
            "/esearch.fcgi",
            {**self._common, "term": query, "retmax": max(1, min(limit, 50)), "sort": "relevance"},
        )
        found = (body or {}).get("esearchresult")
        if not isinstance(found, dict):
            raise ConnectorUnavailableError("PubMed returned an unexpected ESearch answer")
        pmids = [p for p in found.get("idlist") or [] if isinstance(p, str)]
        if not pmids:
            return []
        summaries = self._summaries(pmids)
        documents = (
            to_document(summaries[pmid], method="GET /esearch.fcgi + /esummary.fcgi")
            for pmid in pmids if pmid in summaries  # keep PubMed's relevance order
        )
        return [document for document in documents if document is not None]
