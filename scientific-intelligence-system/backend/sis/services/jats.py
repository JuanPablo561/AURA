"""Deterministic splitter for JATS XML articles (the format of PubMed Central and Europe
PMC full text). No language model is involved.

Unit of splitting: the paragraph, as marked up by the publisher. Each passage keeps the
chain of section titles it sits under and its ordinal within that section, so a fragment
can always be traced back to its place in the article.

Extracted: abstract, body paragraphs, lists, figure and table captions.
NOT extracted: table cells, formulae (replaced by "[formula]"), figures themselves,
supplementary material, footnotes, the reference list and other back matter. Long
paragraphs are not sub-split and short ones are not merged.

The XML comes from an external service, so it is parsed with defusedxml (no external
entities, no entity expansion).
"""

import re
from dataclasses import dataclass
from typing import Any, Literal
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

SPLITTER_VERSION = "jats-paragraph-v1"

_WHITESPACE = re.compile(r"\s+")
_FORMULA = frozenset({"inline-formula", "disp-formula", "tex-math", "math"})
_FLOATS = frozenset({"fig", "table-wrap"})
_DROPPED = frozenset({
    "table-wrap", "fig", "supplementary-material", "graphic", "media", "object-id", "fn",
    "table-wrap-foot",
})
# Block-level elements: their text must not be glued to a neighbour's when the XML has no
# whitespace between them (<list-item>a</list-item><list-item>b</list-item>).
_BLOCKS = frozenset({"p", "list-item", "title", "label", "def", "term", "def-item", "list"})
_CONTAINERS = frozenset({"boxed-text", "fig-group", "table-wrap-group", "disp-quote"})


class JatsError(ValueError):
    """The text is not a JATS article this splitter can read."""


@dataclass(frozen=True)
class Passage:
    section: tuple[str, ...]
    kind: Literal["paragraph", "caption"]
    label: str
    text: str

    @property
    def location(self) -> str:
        return " > ".join((*self.section, self.label))


@dataclass(frozen=True)
class ParsedArticle:
    pmcid: str | None
    title: str | None
    passages: list[Passage]


def _tag(element: Element) -> str:
    tag: Any = element.tag
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _raw(element: Element) -> str:
    parts = [element.text or ""]
    for child in element:
        name = _tag(child)
        if name in _FORMULA:
            parts.append(" [formula] ")
        elif name in _BLOCKS:
            parts.append(f" {_raw(child)} ")
        elif name not in _DROPPED and name:
            parts.append(_raw(child))
        parts.append(child.tail or "")
    return "".join(parts)


def _text(element: Element | None) -> str:
    return _WHITESPACE.sub(" ", _raw(element)).strip() if element is not None else ""


def _child(element: Element, name: str) -> Element | None:
    return next((child for child in element if _tag(child) == name), None)


class _Walker:
    def __init__(self) -> None:
        self.passages: list[Passage] = []
        self._paragraphs: dict[tuple[str, ...], int] = {}

    def _paragraph(self, section: tuple[str, ...], text: str) -> None:
        if text:
            number = self._paragraphs.get(section, 0) + 1
            self._paragraphs[section] = number
            self.passages.append(Passage(section, "paragraph", f"paragraph {number}", text))

    def _caption(self, section: tuple[str, ...], element: Element) -> None:
        caption = _text(_child(element, "caption"))
        if caption:
            fallback = "Figure" if _tag(element) == "fig" else "Table"
            label = _text(_child(element, "label")) or fallback
            self.passages.append(Passage(section, "caption", f"{label} (caption)", caption))

    def walk(self, element: Element, section: tuple[str, ...]) -> None:
        for child in element:
            name = _tag(child)
            if name == "sec":
                title = _text(_child(child, "title")) or "(untitled section)"
                self.walk(child, (*section, title))
            elif name == "p":
                self._paragraph(section, _text(child))
                for nested in child.iter():
                    if _tag(nested) in _FLOATS:
                        self._caption(section, nested)
            elif name == "list":
                self._paragraph(section, _text(child))
            elif name in _FLOATS:
                self._caption(section, child)
            elif name in _CONTAINERS:
                self.walk(child, section)


def parse_jats(xml: str) -> ParsedArticle:
    try:
        root = fromstring(xml)
    except (ParseError, DefusedXmlException, ValueError) as exc:
        raise JatsError(f"not well-formed or not safe XML: {type(exc).__name__}") from exc
    if _tag(root) != "article":
        article = next((e for e in root.iter() if _tag(e) == "article"), None)
        if article is None:
            raise JatsError("no <article> element found")
        root = article

    front, body = _child(root, "front"), _child(root, "body")
    meta = _child(front, "article-meta") if front is not None else None
    pmcid = title = None
    walker = _Walker()
    if meta is not None:
        for article_id in meta:
            if _tag(article_id) == "article-id" and article_id.get("pub-id-type") in (
                "pmcid", "pmc"
            ):
                value = _text(article_id).upper()
                pmcid = pmcid or (value if value.startswith("PMC") else f"PMC{value}")
        title_group = _child(meta, "title-group")
        title = _text(_child(title_group, "article-title")) if title_group is not None else None
        for abstract in meta:
            if _tag(abstract) == "abstract":
                walker.walk(abstract, ("Abstract",))
    if body is not None:
        walker.walk(body, ())
    floats = _child(root, "floats-group")
    if floats is not None:
        walker.walk(floats, ("Figures and tables",))
    return ParsedArticle(pmcid=pmcid, title=title or None, passages=walker.passages)
