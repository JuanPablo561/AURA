"""Crossref connector (official REST API, https://api.crossref.org).

What a Crossref record does and does not establish:
- It establishes that a DOI is registered and gives the publisher-deposited metadata.
- It does NOT establish that a work was peer reviewed. ``journal-article`` and
  ``proceedings-article`` are mapped to PEER_REVIEWED as a convention based on the record
  type; this is an assumption, not a verification.
- Retraction status relies on publishers depositing update notices (``updated-by``). A
  missing notice is not proof that a work has not been retracted.
- Deposited metadata can contain errors; it is reported as retrieved, not corrected.
- Search is Crossref's bibliographic relevance ranking, unfiltered by quality or field:
  results are candidates to assess, not evidence. Supplementary-file records are dropped.
"""

import re
from difflib import SequenceMatcher
from typing import Any
from urllib.parse import quote

from sis import __version__
from sis.connectors.http import ConnectorUnavailableError, HttpClient
from sis.connectors.identifiers import InvalidIdentifierError
from sis.contracts import Provenance, PublicationType, ScientificDocument
from sis.contracts.base import utcnow
from sis.interfaces import ScientificDataConnector

DEFAULT_BASE_URL = "https://api.crossref.org"
_DOI = re.compile(r"^10\.\d{4,9}/\S+$")
_DOI_PREFIXES = ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/",
                 "http://dx.doi.org/", "doi:")
_RETRACTION_UPDATES = frozenset({"retraction", "withdrawal", "removal"})
_ASSUMED_PEER_REVIEWED = frozenset({"journal-article", "proceedings-article"})
_TAGS = re.compile(r"<[^>]+>")
_NON_WORD = re.compile(r"[^\w]+", re.UNICODE)

TITLE_MATCH_THRESHOLD = 0.90


class InvalidDoiError(InvalidIdentifierError):
    pass


def normalize_doi(raw: str) -> str:
    """Strip resolver prefixes, lower-case (DOIs are case-insensitive) and validate syntax."""
    doi = raw.strip()
    lowered = doi.lower()
    for prefix in _DOI_PREFIXES:
        if lowered.startswith(prefix):
            doi = doi[len(prefix):]
            break
    doi = doi.strip().lower()
    if not _DOI.match(doi) or len(doi) > 300:
        raise InvalidDoiError(f"not a syntactically valid DOI: {raw[:80]!r}")
    return doi


def title_similarity(a: str, b: str) -> float:
    """Deterministic similarity in [0, 1] between two titles (difflib ratio on normalised
    text). A screening aid for mismatched citations, not a semantic comparison."""
    def norm(text: str) -> str:
        return _NON_WORD.sub(" ", _TAGS.sub("", text).lower()).strip()

    return SequenceMatcher(None, norm(a), norm(b)).ratio()


def user_agent(contact_email: str = "") -> str:
    base = f"ScientificIntelligenceSystem/{__version__} (research software)"
    # Crossref's "polite pool" asks for a contact address; it is sent only if configured.
    return f"{base} mailto:{contact_email}" if contact_email else base


def _first(values: Any) -> str | None:
    if isinstance(values, list) and values and isinstance(values[0], str):
        return values[0]
    return None


def _year(message: dict[str, Any]) -> int | None:
    for field in ("issued", "published", "published-print", "published-online", "created"):
        parts = (message.get(field) or {}).get("date-parts")
        if parts and parts[0] and isinstance(parts[0][0], int):
            return int(parts[0][0])
    return None


def _authors(message: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for author in message.get("author") or []:
        full = " ".join(p for p in (author.get("given"), author.get("family")) if p)
        full = full or author.get("name") or ""
        if full:
            names.append(full)
    return names


def _publication_type(message: dict[str, Any]) -> PublicationType:
    updates = {str(u.get("type", "")).lower() for u in message.get("updated-by") or []}
    if updates & _RETRACTION_UPDATES:
        return PublicationType.RETRACTED
    work_type = message.get("type")
    if work_type == "posted-content":
        return PublicationType.PREPRINT
    if work_type in _ASSUMED_PEER_REVIEWED:
        return PublicationType.PEER_REVIEWED
    return PublicationType.UNKNOWN


def to_document(message: dict[str, Any], method: str) -> ScientificDocument | None:
    """Map a Crossref work to the contract. Returns None for records without a DOI."""
    doi = message.get("DOI")
    if not isinstance(doi, str) or not doi:
        return None
    abstract = message.get("abstract")
    licenses = message.get("license") or []
    now = utcnow()
    return ScientificDocument(
        title=_first(message.get("title")) or "(no title in the Crossref record)",
        authors=_authors(message),
        year=_year(message),
        journal=_first(message.get("container-title")),
        doi=doi.lower(),
        source_connector="crossref",
        publication_type=_publication_type(message),
        abstract=_TAGS.sub("", abstract).strip() if isinstance(abstract, str) else None,
        license=licenses[0].get("URL") if licenses and isinstance(licenses[0], dict) else None,
        provenance=Provenance(
            source="crossref", created_by="connector.crossref", method=method, retrieved_at=now
        ),
    )


SEARCH_OVERFETCH = 5  # rows requested per wanted result; see CrossrefConnector.search


class CrossrefConnector(ScientificDataConnector):
    def __init__(self, http: HttpClient) -> None:
        self._http = http

    @property
    def source_name(self) -> str:
        return "crossref"

    def fetch(self, identifier: str) -> ScientificDocument | None:
        """Look up one DOI. None means Crossref has no such DOI. Raises InvalidDoiError
        for malformed input and ConnectorUnavailableError when Crossref cannot be reached.
        A record is never synthesised."""
        doi = normalize_doi(identifier)
        body = self._http.get_json(f"/works/{quote(doi, safe='')}")
        if body is None:
            return None
        message = body.get("message")
        if not isinstance(message, dict):
            raise ConnectorUnavailableError("Crossref returned unexpected metadata")
        document = to_document(message, method=f"GET /works/{doi}")
        if document is None or document.doi != doi:
            raise ConnectorUnavailableError("Crossref returned an unexpected DOI")
        return document

    def search(self, query: str, *, limit: int) -> list[ScientificDocument]:
        limit = max(1, min(limit, 50))
        # "component" records are supplementary files of another work, not citable works.
        # They can fill the top rows (seen live), and the API has no filter that excludes
        # a type, so more rows are requested than wanted and the rest is cut after filtering.
        # If supplements fill even those rows, fewer than ``limit`` works are returned.
        rows = min(limit * SEARCH_OVERFETCH, 50)
        body = self._http.get_json("/works", {"query.bibliographic": query, "rows": rows})
        items = ((body or {}).get("message") or {}).get("items") or []
        items = [item for item in items if item.get("type") != "component"]
        documents = (to_document(item, method="GET /works?query.bibliographic") for item in items)
        return [document for document in documents if document is not None][:limit]
