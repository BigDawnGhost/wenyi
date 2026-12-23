"""Project book text once, keeping XML text and tail positions for exact edits."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

import lxml.etree as xml

from ...text.richtext import OBJECT_CHAR, Placeholder, RichText
from ...text.units import Unit
from ..markup.contracts import _ATOMIC_INLINE_TAGS, _BLOCK_CANDIDATE_TAGS, _HEADING_TAGS

_CONTAINERS = _BLOCK_CANDIDATE_TAGS | {
    "section",
    "article",
    "nav",
    "main",
    "aside",
    "header",
    "footer",
    "body",
    "pre",
    "figure",
    "address",
    "caption",
    "table",
    "tr",
    "ol",
    "ul",
    "dl",
}
_SKIP = _ATOMIC_INLINE_TAGS | {"script", "style", "template", "noscript", "rt", "rp"}
_METADATA = {"title", "creator", "contributor", "description", "subject", "publisher", "rights"}


def tag(element) -> str:
    return xml.QName(element).localname.lower()


def _role(element, inherited: str) -> str:
    name = tag(element)
    types = element.get("{http://www.idpf.org/2007/ops}type", "").split()
    roles = element.get("role", "").split()
    if {"footnote", "endnote", "rearnote"} & set(types) or {"doc-footnote", "doc-endnote"} & set(
        roles
    ):
        return "note"
    if name == "nav":
        return "navigation"
    if inherited in ("navigation", "note"):
        return inherited
    return "title" if name in _HEADING_TAGS else "body"


XmlField = tuple[int, Literal["text", "tail"]]


@dataclass(frozen=True)
class Binding:
    unit: Unit
    fields: tuple[tuple[XmlField | None, str], ...]
    anchor: str | None


def bindings(resource: str, nodes: list, *, opf: bool) -> Iterator[Binding]:
    """Split on structural elements, not inline markup. Never concatenate across objects."""
    indices = {el: i for i, el in enumerate(nodes)}

    def walk(element, role: str) -> Iterator[Binding]:
        pieces: list[tuple[XmlField | None, str]] = []
        node = indices[element]
        name = tag(element)
        meta = {"resource": resource, "node": node, "tag": name, "anchor": element.get("id")}
        if name in _HEADING_TAGS:
            meta["level"] = int(name[1])

        def bind(key: str) -> Binding:
            text = "".join(value for _, value in pieces)
            objects = tuple(Placeholder() for _ in range(text.count(OBJECT_CHAR)))
            unit = Unit(
                RichText(text, objects),
                dict(meta),
                id=f"{resource}:{key}",
                group=resource,
                role=role,
            )
            return Binding(unit, tuple(pieces), element.get("id"))

        def flush() -> Iterator[Binding]:
            first = next((k for k, value in pieces if k is not None and value.strip()), None)
            if first is not None:
                yield bind(f"{first[0]}:{first[1]}")
            pieces.clear()

        def inline(parent) -> Iterator[Binding]:
            if parent.text:
                pieces.append(((indices[parent], "text"), parent.text))
            for child in parent:
                if child not in indices:
                    # Comments and unresolved entities have no stable element index.
                    yield from flush()
                    if child.tail and child.tail.strip():
                        pieces.append((None, child.tail))
                        yield bind(f"{indices[parent]}:comment:{parent.index(child)}")
                        pieces.clear()
                    continue
                child_tag = tag(child)
                if child_tag == "br":
                    pieces.append((None, "\n"))
                elif (
                    child_tag in _SKIP
                    or "hidden" in child.attrib
                    or child.get("aria-hidden") == "true"
                ):
                    pieces.append((None, OBJECT_CHAR))
                elif child_tag in _CONTAINERS:
                    yield from flush()
                    yield from walk(child, _role(child, role))
                else:
                    yield from inline(child)
                if child.tail:
                    pieces.append(((indices[child], "tail"), child.tail))

        yield from inline(element)
        yield from flush()

    root = nodes[0]
    if opf:
        for element in root.findall("{*}metadata/*"):
            if element in indices and tag(element) in _METADATA:
                yield from walk(element, "metadata")
    elif tag(root) == "ncx":
        for element in nodes:
            if tag(element) == "text" and element.getparent() is not None:
                yield from walk(
                    element, "metadata" if tag(element.getparent()) == "doctitle" else "navigation"
                )
    else:
        for title in root.findall("{*}head/{*}title"):
            yield from walk(title, "page-title")
        for body in root.findall("{*}body"):
            yield from walk(body, "body")
