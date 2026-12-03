"""Europe PMC connector (official RESTful web service,
https://www.ebi.ac.uk/europepmc/webservices/rest).

What a Europe PMC record does and does not establish:
- It establishes that the work is indexed by Europe PMC (MEDLINE/PubMed records, PubMed
  Central, preprint servers and a few other sources) and gives the indexed metadata.
- Absence is NOT proof that a work does not exist: Europe PMC covers the life sciences,
  not all scholarly literature. Engineering or materials journals may be missing.
- Peer review is not recorded; see ``sis.connectors.pubtypes`` for the convention used.
- Retraction status relies on the "Retracted Publication" type assigned by NLM, which
  can lag behind the publisher's notice.
- Search uses Europe PMC's query language and relevance ranking, unfiltered by quality.

Full text: ``full_text_xml`` returns the JATS XML of an article in the open-access
subset. The service answers HTTP 500 both when it is failing and when an article has no
full text, so availability is never inferred from that call: ``describe`` reads it from
the record (``isOpenAccess`` and ``inEPMC``) first, and any failure of the full-text call
itself is reported as "could not be consulted", never as "does not exist".
"""

from typing import Any

from sis.connectors.crossref import normalize_doi
from sis.connectors.http import ConnectorUnavailableError, HttpClient
from sis.connectors.identifiers import (
    IdentifierKind,
    normalize_pmcid,
    normalize_pmid,
    strip_markup,
)
from sis.connectors.pubtypes import classify_nlm_types
from sis.contracts import Provenance, ScientificDocument
from sis.contracts.base import utcnow
from sis.interfaces import ScientificDataConnector

DEFAULT_BASE_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest"
SOURCE = "europe_pmc"


def classify_identifier(raw: str) -> tuple[IdentifierKind, str]:
    """Decide whether the input is a PMCID, a PMID or a DOI, and normalise it. Raises
    InvalidIdentifierError (InvalidDoiError for DOI-like input) when it is none of them."""
    value = raw.strip()
    lowered = value.lower()
    if lowered.startswith("pmc"):
        return "pmcid", normalize_pmcid(value)
    if lowered.startswith("pmid:") or value.isdigit():
        return "pmid", normalize_pmid(value)
    return "doi", normalize_doi(value)


def _query_for(kind: IdentifierKind, value: str) -> str:
    if kind == "pmid":
        return f"EXT_ID:{value} AND SRC:MED"
    if kind == "pmcid":
        return f"PMCID:{value}"
    return f'DOI:"{value}"'


def _text(value: Any) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def _authors(result: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for author in (result.get("authorList") or {}).get("author") or []:
        first, last = _text(author.get("firstName")), _text(author.get("lastName"))
        name = f"{first} {last}" if first and last else (
            _text(author.get("fullName")) or _text(author.get("collectiveName"))
        )
        if name:
            names.append(name)
    return names


def _year(result: dict[str, Any]) -> int | None:
    raw = result.get("pubYear")
    if isinstance(raw, str) and raw.isdigit():
        return int(raw)
    return raw if isinstance(raw, int) else None


def to_document(result: dict[str, Any], method: str) -> ScientificDocument | None:
    """Map a Europe PMC "core" result to the contract. Returns None for records that carry
    no DOI, PMID or PMCID (e.g. some patents and agricultural records)."""
    doi, pmid, pmcid = _text(result.get("doi")), _text(result.get("pmid")), _text(
        result.get("pmcid")
    )
    if not (doi or pmid or pmcid):
        return None
    journal = _text(((result.get("journalInfo") or {}).get("journal") or {}).get("title"))
    publisher = _text((result.get("bookOrReportDetails") or {}).get("publisher"))
    types = (result.get("pubTypeList") or {}).get("pubType") or []
    is_preprint = result.get("source") == "PPR"
    abstract = _text(result.get("abstractText"))
    return ScientificDocument(
        title=strip_markup(_text(result.get("title")) or "") or "(no title in the record)",
        authors=_authors(result),
        year=_year(result),
        # A preprint server is not a journal; it is kept out of the journal field.
        journal=journal if journal else (None if is_preprint else publisher),
        doi=doi.lower() if doi else None,
        pmid=pmid,
        pmcid=pmcid.upper() if pmcid else None,
        source_connector=SOURCE,
        publication_type=classify_nlm_types(types, preprint_source=is_preprint),
        abstract=strip_markup(abstract) if abstract else None,
        license=_text(result.get("license")),
        provenance=Provenance(
            source=SOURCE, created_by="connector.europe_pmc", method=method,
            retrieved_at=utcnow(),
        ),
    )


class EuropePmcConnector(ScientificDataConnector):
    def __init__(self, http: HttpClient) -> None:
        self._http = http

    @property
    def source_name(self) -> str:
        return SOURCE

    def _results(self, query: str, page_size: int) -> list[dict[str, Any]]:
        body = self._http.get_json(
            "/search",
            {"query": query, "format": "json", "resultType": "core", "pageSize": page_size},
        )
        results = ((body or {}).get("resultList") or {}).get("result") or []
        return [result for result in results if isinstance(result, dict)]

    def fetch(self, identifier: str) -> ScientificDocument | None:
        """Look up one PMID, PMCID or DOI. None means Europe PMC does not index it. Raises
        InvalidIdentifierError for malformed input and ConnectorUnavailableError when the
        service cannot be reached. A record is never synthesised."""
        described = self.describe(identifier)
        return described[0] if described is not None else None

    def describe(self, identifier: str) -> tuple[ScientificDocument, bool] | None:
        """Like ``fetch``, plus whether Europe PMC holds open-access full text for the
        work (the record says ``isOpenAccess`` and ``inEPMC``)."""
        kind, value = classify_identifier(identifier)
        query = _query_for(kind, value)
        for result in self._results(query, page_size=5):
            # The service matches loosely; accept only a record carrying this exact identifier.
            found = _text(result.get(kind))
            if found is not None and found.lower() == value.lower():
                document = to_document(result, method=f"GET /search?query={query}")
                if document is None:
                    return None
                has_full_text = result.get("isOpenAccess") == "Y" and result.get("inEPMC") == "Y"
                return document, has_full_text
        return None

    def full_text_xml(self, pmcid: str) -> str:
        """JATS XML of an open-access article. Call only after ``describe`` reported full
        text. Raises ConnectorUnavailableError on any failure: the service does not
        distinguish "no full text" from "internal error"."""
        normalized = normalize_pmcid(pmcid)
        text = self._http.get_text(f"/{normalized}/fullTextXML")
        if text is None or not text.strip():
            raise ConnectorUnavailableError(f"Europe PMC returned no full text for {normalized}")
        return text

    def search(self, query: str, *, limit: int) -> list[ScientificDocument]:
        results = self._results(query, page_size=max(1, min(limit, 50)))
        documents = (to_document(result, method="GET /search") for result in results)
        return [document for document in documents if document is not None]
