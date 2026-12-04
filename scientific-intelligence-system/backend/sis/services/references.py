"""Check a cited DOI or PMID against the selected bibliographic index.

Crossref and DataCite handle DOIs and PubMed handles PMIDs. This checks existence, recorded
publication type and optionally the title. Claim–source correspondence is part of
the Evidence Verification work of Phase 2.
"""

from collections.abc import Callable
from enum import StrEnum
from typing import Literal, Protocol, overload

from pydantic import Field

from sis.connectors.crossref import TITLE_MATCH_THRESHOLD, normalize_doi, title_similarity
from sis.connectors.http import ConnectorUnavailableError
from sis.connectors.identifiers import InvalidIdentifierError, normalize_pmid
from sis.contracts import PublicationType, ScientificDocument, SISModel


class ReferenceLookup(Protocol):
    @property
    def source_name(self) -> str: ...

    def fetch(self, identifier: str) -> ScientificDocument | None: ...


class ReferenceStatus(StrEnum):
    FOUND = "found"
    FOUND_RETRACTED = "found_retracted"
    FOUND_TITLE_MISMATCH = "found_title_mismatch"
    NOT_FOUND = "not_found"
    INVALID_IDENTIFIER = "invalid_identifier"
    SOURCE_UNAVAILABLE = "source_unavailable"  # unknown — never to be read as "not found"


class _CitedTitle(SISModel):
    title: str | None = Field(
        default=None, max_length=1000, description="Cited title, to detect mismatched citations."
    )


class ReferenceInput(_CitedTitle):
    doi: str = Field(min_length=1, max_length=400)


class PubMedReferenceInput(_CitedTitle):
    pmid: str = Field(min_length=1, max_length=40)


class _ReferenceDetails(SISModel):
    status: ReferenceStatus
    source: str
    document: ScientificDocument | None = None
    title_similarity: float | None = Field(
        default=None, description="difflib ratio on normalised titles, in [0, 1]."
    )
    detail: str = ""


class ReferenceCheck(_ReferenceDetails):
    input_doi: str
    normalized_doi: str | None = None


class PubMedReferenceCheck(_ReferenceDetails):
    input_pmid: str
    normalized_pmid: str | None = None


@overload
def verify_reference(
    reference: ReferenceInput, connector: ReferenceLookup, *,
    fallback: ReferenceLookup | None = None,
) -> ReferenceCheck: ...


@overload
def verify_reference(
    reference: PubMedReferenceInput, connector: ReferenceLookup
) -> PubMedReferenceCheck: ...


def verify_reference(
    reference: ReferenceInput | PubMedReferenceInput, connector: ReferenceLookup, *,
    fallback: ReferenceLookup | None = None,
) -> ReferenceCheck | PubMedReferenceCheck:
    if isinstance(reference, ReferenceInput):
        identifier, details = _check_reference(
            reference.doi, reference.title, connector, normalize_doi, "DOI", fallback=fallback
        )
        return ReferenceCheck(
            input_doi=reference.doi, normalized_doi=identifier, **details.model_dump()
        )
    identifier, details = _check_reference(
        reference.pmid, reference.title, connector, normalize_pmid, "PMID"
    )
    return PubMedReferenceCheck(
        input_pmid=reference.pmid, normalized_pmid=identifier, **details.model_dump()
    )


def _check_reference(
    raw_identifier: str,
    title: str | None,
    connector: ReferenceLookup,
    normalize: Callable[[str], str],
    kind: Literal["DOI", "PMID"],
    *,
    fallback: ReferenceLookup | None = None,
) -> tuple[str | None, _ReferenceDetails]:
    source = connector.source_name
    try:
        identifier = normalize(raw_identifier)
    except InvalidIdentifierError as exc:
        return None, _ReferenceDetails(
            status=ReferenceStatus.INVALID_IDENTIFIER, source=source, detail=str(exc),
        )
    lookups = (connector,) if fallback is None else (connector, fallback)
    for lookup in lookups:
        source = lookup.source_name
        try:
            document = lookup.fetch(identifier)
        except ConnectorUnavailableError as exc:
            return identifier, _ReferenceDetails(
                status=ReferenceStatus.SOURCE_UNAVAILABLE, source=source,
                detail=f"{exc}. Existence is unknown; retry later.",
            )
        if document is not None:
            break
    else:
        detail = (
            f"No DOI record found in {' or '.join(item.source_name for item in lookups)}. "
            "Check the cited identifier and registration agency."
            if kind == "DOI"
            else "No such PMID is indexed in PubMed. Check the cited identifier."
        )
        return identifier, _ReferenceDetails(
            status=ReferenceStatus.NOT_FOUND, source=source, detail=detail,
        )

    similarity: float | None = None
    status = ReferenceStatus.FOUND
    registration = "DOI is registered" if kind == "DOI" else "PMID is indexed in PubMed"
    detail = f"{registration}. Existence only: claim-source correspondence is not checked."
    if title:
        similarity = round(title_similarity(title, document.title), 4)
        if similarity < TITLE_MATCH_THRESHOLD:
            status = ReferenceStatus.FOUND_TITLE_MISMATCH
            detail = (
                f"The {kind} exists but its registered title differs from the cited title "
                f"(similarity {similarity:.2f} < {TITLE_MATCH_THRESHOLD}). Check the citation."
            )
    if document.publication_type is PublicationType.RETRACTED:
        status = ReferenceStatus.FOUND_RETRACTED  # the most important thing to tell the user
        detail = {
            "crossref": "This work has a retraction/withdrawal notice registered in Crossref.",
            "datacite": "DataCite metadata records a withdrawal date for this resource.",
            "pubmed": "PubMed indexes this work as a retracted publication.",
        }.get(source, f"{source} records a retraction or withdrawal for this work.")
    return identifier, _ReferenceDetails(
        status=status, source=source, document=document, title_similarity=similarity, detail=detail,
    )
