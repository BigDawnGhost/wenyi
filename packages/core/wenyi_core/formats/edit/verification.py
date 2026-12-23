"""Compare actual EPUB members, independent of ZIP compression and timestamps.

The inventory reads both archives with Python's own ZIP implementation, so that a defect of the
native renderer cannot confirm itself.
"""

from __future__ import annotations

import json
from hashlib import sha256
from zipfile import ZipFile

from ..markup import _epub_native
from .epub import inspect_epub

EPUB_MIMETYPE = b"application/epub+zip"


def _inventory(archive: ZipFile) -> dict[str, str]:
    entries = {}
    for name in archive.namelist():
        if name in entries:
            raise ValueError("Duplicate EPUB archive members")
        checksum = sha256()
        with archive.open(name) as stream:
            while chunk := stream.read(1024 * 1024):
                checksum.update(chunk)
        entries[name] = checksum.hexdigest()
    return entries


def unexpected_members(source: str, overrides: dict[str, bytes], candidate: str) -> list[str]:
    """Derive the expected inventory from stored content, independently of the renderer."""
    with ZipFile(source) as original, ZipFile(candidate) as actual:
        expected = _inventory(original)
        observed = _inventory(actual)
    if overrides:
        expected.update((name, sha256(data).hexdigest()) for name, data in overrides.items())
        expected["mimetype"] = sha256(EPUB_MIMETYPE).hexdigest()
    return sorted(
        name
        for name in expected.keys() | observed.keys()
        if expected.get(name) != observed.get(name)
    )


def edit_changes(
    before: str, after: str, reports: tuple[dict, dict], validation: dict
) -> list[dict]:
    """List what an edit changes, with ``id``, ``before`` and ``after`` in every row.

    Adding, moving or removing contents entries renumbers the XML nodes of a directory. Such
    a directory is one row holding its entries instead of unrelated field differences.
    """
    report = compare_epub(before, after, reports)
    rebuilt = {*report["structural_members"], *report["added"]}

    def entries(path: str, key: str) -> list[dict]:
        return [
            {"title": row["title"], "destination": row["target_key"], "depth": row["depth"]}
            for row in validation.get(key, ())
            if row["toc_path"] == path
        ]

    return report["changes"] + [
        {
            "id": path,
            "resource": path,
            "before": entries(path, "navigation_before"),
            "after": entries(path, "navigation"),
        }
        for path in dict.fromkeys(row["toc_path"] for row in validation.get("navigation", ()))
        if path in rebuilt
    ]


def compare_epub(before: str, after: str, reports: tuple[dict, dict] | None = None) -> dict:
    """Compare two archives. Pass their inspection reports when they already exist."""
    old, new = reports or (inspect_epub(before), inspect_epub(after))
    members = json.loads(_epub_native.epub_compare(before, after, old["resources"]))
    return {
        "identical_members": not any(
            members[key] for key in ("added", "removed", "modified_members")
        ),
        **members,
        "spine_order_changed": old["spine"] != new["spine"],
        "navigation_changed": old["navigation"] != new["navigation"],
        "total": len(members["changes"]),
        "issues": new["issues"],
    }
