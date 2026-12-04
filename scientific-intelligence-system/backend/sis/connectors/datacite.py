"""Exact DOI lookup in the public DataCite REST API."""

from html import unescape
from typing import Any
from urllib.parse import quote

from sis.connectors.crossref import normalize_doi
from sis.connectors.http import ConnectorUnavailableError, HttpClient
from sis.connectors.identifiers import InvalidIdentifierError, strip_markup
from sis.contracts import Provenance, PublicationType, ScientificDocument
from sis.contracts.base import utcnow


def _objects(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _text(value: Any) -> str:
    return unescape(strip_markup(value)).strip() if isinstance(value, str) else ""


def _authors(attributes: dict[str, Any]) -> list[str]:
    names = []
    for creator in _objects(attributes.get("creators")):
        personal_name = " ".join(filter(None, (
            _text(creator.get("givenName")), _text(creator.get("familyName")),
        )))
        name = personal_name or _text(creator.get("name"))
        if name:
            names.append(name)
    return names


def _publication_type(attributes: dict[str, Any]) -> PublicationType:
    # DataCite schema dateType Withdrawn explicitly records removal. A relation to a newer
    # version, a tombstone-like title, or absence of a withdrawal date proves nothing about it.
    if any(
        date.get("dateType") == "Withdrawn" and _text(date.get("date"))
        for date in _objects(attributes.get("dates"))
    ):
        return PublicationType.RETRACTED
    types = attributes.get("types")
    if isinstance(types, dict) and types.get("resourceTypeGeneral") == "Preprint":
        return PublicationType.PREPRINT
    return PublicationType.UNKNOWN


class DataCiteConnector:
    def __init__(self, http: HttpClient) -> None:
        self._http = http

    @property
    def source_name(self) -> str:
        return "datacite"

    def fetch(self, identifier: str) -> ScientificDocument | None:
        doi = normalize_doi(identifier)
        path = f"/dois/{quote(doi, safe='')}"
        body = self._http.get_json(path)
        if body is None:
            return None
        data = body.get("data")
        attributes = data.get("attributes") if isinstance(data, dict) else None
        if not isinstance(attributes, dict):
            raise ConnectorUnavailableError("DataCite returned unexpected metadata")

        returned_doi = attributes.get("doi")
        try:
            matches_doi = isinstance(returned_doi, str) and normalize_doi(returned_doi) == doi
        except InvalidIdentifierError:
            matches_doi = False
        if not matches_doi:
            raise ConnectorUnavailableError("DataCite returned an unexpected DOI")

        titles = _objects(attributes.get("titles"))
        primary_title = next(
            (title for item in titles if not item.get("titleType")
             and (title := _text(item.get("title")))), "",
        )
        title = primary_title or next(
            (title for item in titles if (title := _text(item.get("title")))), "",
        )
        if not title:
            raise ConnectorUnavailableError("DataCite returned a record without a title")

        year = attributes.get("publicationYear")
        abstract = next(
            (text for item in _objects(attributes.get("descriptions"))
             if item.get("descriptionType") == "Abstract"
             and (text := _text(item.get("description")))), None,
        )
        license_uri = next(
            (uri for item in _objects(attributes.get("rightsList"))
             if (uri := _text(item.get("rightsUri")))), None,
        )
        return ScientificDocument(
            title=title,
            authors=_authors(attributes),
            year=year if isinstance(year, int) and 1600 <= year <= 2200 else None,
            doi=doi,
            source_connector=self.source_name,
            publication_type=_publication_type(attributes),
            abstract=abstract,
            license=license_uri,
            provenance=Provenance(
                source=self.source_name, created_by="connector.datacite",
                method=f"GET {path}", retrieved_at=utcnow(),
            ),
        )
