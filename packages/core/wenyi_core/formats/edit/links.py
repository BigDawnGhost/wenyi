"""Directed EPUB references, including non-spine navigation and OPF guide entries."""

from __future__ import annotations

from collections.abc import Iterator

from ..markup.anchors import ResolvedEpubHref, resolve_epub_href
from .text import tag


def anchors(element) -> list[str]:
    values = [element.get("id")]
    if tag(element) == "a":
        values.append(element.get("name"))
    return list(dict.fromkeys(v for v in values if v))


def references(resource: str, element) -> Iterator[tuple[str, ResolvedEpubHref]]:
    for attr in ("href", "src", "{http://www.w3.org/1999/xlink}href"):
        raw = element.get(attr)
        if raw:
            yield attr, resolve_epub_href(resource, raw)


def links(resource: str, nodes: list) -> Iterator[dict]:
    for index, element in enumerate(nodes):
        for attr, link in references(resource, element):
            label = (
                "".join(element.itertext()).strip() if tag(element) == "a" else element.get("title")
            )
            yield {
                "resource": resource,
                "node": index,
                "tag": tag(element),
                "field": attr,
                "raw_href": link.raw_href,
                "resource_href": link.resource_href,
                "fragment": link.fragment,
                "target_key": link.target_key,
                "external": link.external,
                "label": label,
                "type": element.get("type") or element.get("{http://www.idpf.org/2007/ops}type"),
            }
