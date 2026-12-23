"""Bind the native EPUB editor to units and decide which edited archives are acceptable."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Literal

from ...text.richtext import OBJECT_CHAR, Placeholder, RichText
from ...text.units import Unit
from ..ingest.epub_reader import read_epub
from ..markup import _epub_native

XmlField = tuple[int, Literal["text", "tail"]]


@dataclass(frozen=True)
class Binding:
    """A unit and the XML fields its text is made of. Breaks, objects and readings have none."""

    unit: Unit
    fields: tuple[tuple[XmlField | None, str], ...]
    anchor: str | None


def _objects(row: dict[str, Any]) -> Iterator[Placeholder]:
    """Describe every object character in order, including one the book itself contains."""
    known = iter(row["objects"])
    for node, _, value in row["pieces"]:
        if node is None and value == OBJECT_CHAR:
            item = next(known)
            data = {key: item[key] for key in ("kind", "href") if key in item}
            yield Placeholder(data, item["hint"], note=item["note"])
        else:
            yield from (Placeholder() for _ in range(value.count(OBJECT_CHAR)))


def _binding(row: dict[str, Any]) -> Binding:
    text = "".join(value for _, _, value in row["pieces"])
    meta = {key: row[key] for key in ("resource", "node", "tag", "anchor")}
    if row["tag"] in ("h1", "h2", "h3", "h4", "h5", "h6"):
        meta["level"] = int(row["tag"][1])
    unit = Unit(
        RichText(text, tuple(_objects(row)), readings=row["readings"]),
        meta,
        id=row["id"],
        group=row["resource"],
        role=row["role"],
    )
    fields = tuple(
        (None if node is None else (node, field), value) for node, field, value in row["pieces"]
    )
    return Binding(unit, fields, row["anchor"])


def inspect_epub(path: str, resource: str | None = None, *, content: bool = False) -> dict:
    """Check links and structure, adding units and link evidence for ``content``.

    With ``resource``, list the XML elements of that member instead.
    """
    if resource is not None:
        return json.loads(_epub_native.epub_nodes(path, resource))
    report = json.loads(_epub_native.epub_inspect(path, content))
    if content:
        report["bindings"] = [_binding(row) for row in report["bindings"]]
    return report


def patch_members(path: str, operations: list[dict]) -> dict[str, bytes]:
    """Build replacement members without changing the original archive.

    A field edit replaces only its own range of the source, so other markup stays as written.
    """
    return _epub_native.epub_patch(path, json.dumps(operations).encode())


def render_epub(path: str, overrides: dict[str, bytes], output: str) -> str:
    _epub_native.epub_render(path, overrides, output)
    return output


def validate_epub(before: dict, after: dict, candidate: str, *, preview_toc: bool = False) -> dict:
    """Accept a candidate by the reports on the original and on it, and by reading it."""

    def issues(report):
        # Inserting contents entries shifts unrelated landmarks' XML node numbers.
        # Their paths and hrefs, including multiplicity, still identify the same issues.
        return Counter(
            tuple(
                sorted(
                    (key, value)
                    for key, value in item.items()
                    if key != "node" or item["resource"] not in report["toc_paths"]
                )
            )
            for item in report["issues"]
        )

    if issues(after) - issues(before):
        raise ValueError("The edit introduces invalid XML, duplicate IDs or broken internal links")
    doc = read_epub(candidate, "auto", "zh")
    if not doc.chapters:
        raise ValueError("Repaired EPUB has no readable chapters")
    result = {
        "chapters": [{"index": c.index, "title": c.title, "href": c.href} for c in doc.chapters],
        "remaining_issues": after["issues"],
    }
    if preview_toc:
        ambiguous = {
            (issue["resource"], issue["id"])
            for issue in after["issues"]
            if issue["issue"] == "duplicate_id"
        }
        if any((r["resource_href"], r["fragment"]) in ambiguous for r in after["navigation"]):
            raise ValueError("TOC points to an ambiguous fragment")
        broken = {
            (issue["resource"], issue["href"])
            for issue in after["issues"]
            if issue["issue"] == "broken_link"
        }
        if any((r["toc_path"], r["raw_href"]) in broken for r in after["navigation"]):
            raise ValueError("Edited navigation still contains broken internal links")
        result["navigation_before"] = before["navigation"]
        result["navigation"] = after["navigation"]
    return result
