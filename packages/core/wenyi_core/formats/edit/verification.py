"""Compare actual EPUB members, independent of ZIP compression and timestamps."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
from zipfile import ZipFile

from .epub import EPUB_MIMETYPE, _nodes, _parse, inspect_epub
from .links import anchors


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


def _topology(nodes: list) -> list[tuple]:
    return [(el.tag, len(el)) for el in nodes]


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
    changes = []
    structural = []
    lost = []
    with ZipFile(before) as left, ZipFile(after) as right:
        a, b = _inventory(left), _inventory(right)
        modified = [name for name in a if name in b and a[name] != b[name]]
        added = sorted(b.keys() - a.keys())
        removed = sorted(a.keys() - b.keys())
        for name in (*modified, *removed):
            if name not in old["resources"]:
                continue
            try:
                first = _nodes(_parse(left.read(name)))
                second = _nodes(_parse(right.read(name))) if name in b else []
            except ValueError:
                structural.append(name)
                continue
            missing = Counter(key for el in first for key in anchors(el))
            missing.subtract(key for el in second for key in anchors(el))
            lost.extend({"resource": name, "anchor": key} for key in missing.elements())
            if _topology(first) != _topology(second):
                structural.append(name)
                continue
            for index, (x, y) in enumerate(zip(first, second)):
                fields = [("text", x.text, y.text), ("tail", x.tail, y.tail)]
                fields.extend(
                    ("@" + attr, x.get(attr), y.get(attr))
                    for attr in sorted(set(x.keys()) | set(y.keys()))
                )
                for field, previous, current in fields:
                    if previous == current:
                        continue
                    changes.append(
                        {
                            "id": f"{name}:{index}:{field}",
                            "resource": name,
                            "node": index,
                            "field": field,
                            "before": previous,
                            "after": current,
                        }
                    )
    return {
        "identical_members": not (added or removed or modified),
        "added": added,
        "removed": removed,
        "modified_members": modified,
        "spine_order_changed": old["spine"] != new["spine"],
        "navigation_changed": old["navigation"] != new["navigation"],
        "anchors_removed": lost,
        "structural_members": structural,
        "total": len(changes),
        "changes": changes,
        "issues": new["issues"],
    }
