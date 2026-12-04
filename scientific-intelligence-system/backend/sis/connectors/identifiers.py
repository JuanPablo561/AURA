"""Syntax of the literature identifiers the connectors accept. Validation here is purely
syntactic: a well-formed identifier may still not exist, which only the source can tell."""

import re
from typing import Literal

IdentifierKind = Literal["doi", "pmid", "pmcid"]

_PMID = re.compile(r"^[1-9]\d{0,8}$")
_PMCID = re.compile(r"^PMC[1-9]\d{0,8}$")


class InvalidIdentifierError(ValueError):
    pass


def normalize_pmid(raw: str) -> str:
    value = raw.strip()
    if value.lower().startswith("pmid:"):
        value = value[5:].strip()
    if not _PMID.match(value):
        raise InvalidIdentifierError(f"not a syntactically valid PMID: {raw[:80]!r}")
    return value


def normalize_pmcid(raw: str) -> str:
    value = raw.strip().upper()
    if value.startswith("PMCID:"):
        value = value[6:].strip()
    if not _PMCID.match(value):
        raise InvalidIdentifierError(f"not a syntactically valid PMCID: {raw[:80]!r}")
    return value


def strip_markup(text: str) -> str:
    """Remove inline markup (<i>, <sub>, JATS tags) that sources embed in titles/abstracts."""
    return re.sub(r"<[^>]+>", "", text).strip()
