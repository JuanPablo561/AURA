"""Deduplication rules shared by every repository implementation, so the in-memory and
SQL stores cannot disagree about what "the same document" means.

Two records describe the same work when they share ANY identifier (DOI, PMID or PMCID).
That lets a work saved from Crossref by DOI and later from PubMed by PMID end up as one
document, provided the second record carries the first one's identifier.

Known limit: if two stored documents turn out to be the same work only through a third
record (one stored with a DOI only, another with a PMID only), they are not fused; the
oldest one is enriched and the other stays as it is.
"""

from sis.contracts import PublicationType, ScientificDocument
from sis.contracts.base import utcnow

_BOOKKEEPING = {"id", "version", "created_at", "updated_at", "provenance"}
_IDENTIFIERS = ("doi", "pmid", "pmcid")
_FILL_IF_MISSING = (*_IDENTIFIERS, "year", "journal", "abstract", "license")


def identifier_keys(document: ScientificDocument) -> list[str]:
    """Every canonical identity of a document, most authoritative first."""
    keys: list[str] = []
    if document.doi:
        keys.append(f"doi:{document.doi.strip().lower()}")  # DOIs are case-insensitive
    if document.pmid:
        keys.append(f"pmid:{document.pmid.strip()}")
    if document.pmcid:
        keys.append(f"pmcid:{document.pmcid.strip().upper()}")
    if not keys:
        raise ValueError("document has no identifier")  # the contract already forbids this
    return keys


def identifier_key(document: ScientificDocument) -> str:
    """Primary identity: DOI first, then PMID, then PMCID."""
    return identifier_keys(document)[0]


def _comparable(document: ScientificDocument) -> dict[str, object]:
    """Metadata that counts as content. DOIs are case-insensitive, so a different
    spelling of the same DOI is not a change."""
    data = document.model_dump(exclude=_BOOKKEEPING)
    if data.get("doi"):
        data["doi"] = str(data["doi"]).strip().lower()
    return data


def merge(existing: ScientificDocument, incoming: ScientificDocument) -> ScientificDocument:
    """Combine a stored document with another retrieval of the same work.

    Identity (id, created_at) is always kept, and an identifier already known is never
    dropped. The version is incremented only if something really changed.

    - Same source: the stored record is refreshed with the newer one (this is how a
      retraction registered after the first save is picked up).
    - Different source: the stored record keeps its descriptive metadata (sources format
      titles and author names differently, and flipping between them would be noise) and
      is only *enriched*: missing identifiers, year, journal, abstract and licence are
      filled in, and a retraction or preprint flag reported by the other source is taken.
      Provenance stays that of the first source.
    """
    if existing.source_connector == incoming.source_connector:
        carried = {
            name: getattr(existing, name) for name in _IDENTIFIERS
            if getattr(incoming, name) is None and getattr(existing, name) is not None
        }
        candidate = incoming.model_copy(update=carried)
    else:
        updates: dict[str, object] = {
            name: getattr(incoming, name) for name in _FILL_IF_MISSING
            if getattr(existing, name) is None and getattr(incoming, name) is not None
        }
        if incoming.publication_type is PublicationType.RETRACTED or (
            existing.publication_type is PublicationType.UNKNOWN
            and incoming.publication_type is not PublicationType.UNKNOWN
        ):
            updates["publication_type"] = incoming.publication_type
        candidate = existing.model_copy(update=updates)

    if _comparable(existing) == _comparable(candidate):
        return existing
    return candidate.model_copy(
        update={
            "id": existing.id,
            "created_at": existing.created_at,
            "version": existing.version + 1,
            "updated_at": utcnow(),
        }
    )
