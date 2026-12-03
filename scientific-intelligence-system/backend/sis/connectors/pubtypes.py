"""Mapping of NLM publication types (used by PubMed and by Europe PMC's MEDLINE records)
to the contract's coarse ``PublicationType``.

This is a convention, not a verification: NLM does not record whether an item was peer
reviewed. "Journal Article" is taken as PEER_REVIEWED unless the record is also typed as
one of the item kinds that journals normally publish without external review.
"""

from collections.abc import Iterable

from sis.contracts import PublicationType

_RETRACTED = "retracted publication"
_PREPRINT = "preprint"
_ASSUMED_PEER_REVIEWED = frozenset({"journal article", "research-article", "review-article"})
_USUALLY_NOT_REVIEWED = frozenset({
    "editorial", "letter", "comment", "news", "newspaper article", "published erratum",
    "retraction of publication", "expression of concern", "biography", "interview",
    "portrait", "address", "lecture", "congress",
})


def classify_nlm_types(types: Iterable[str], *, preprint_source: bool = False) -> PublicationType:
    lowered = {t.strip().lower() for t in types if isinstance(t, str)}
    if _RETRACTED in lowered:
        return PublicationType.RETRACTED
    if preprint_source or _PREPRINT in lowered:
        return PublicationType.PREPRINT
    if lowered & _USUALLY_NOT_REVIEWED:
        return PublicationType.UNKNOWN
    if lowered & _ASSUMED_PEER_REVIEWED:
        return PublicationType.PEER_REVIEWED
    return PublicationType.UNKNOWN
