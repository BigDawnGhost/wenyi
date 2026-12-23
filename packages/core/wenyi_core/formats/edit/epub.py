"""Handle EPUB container members without extracting files or resolving external resources."""

from __future__ import annotations

from collections import Counter, defaultdict
from copy import copy
from shutil import copyfileobj
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import lxml.etree as xml

from ..ingest.epub_package import _find_opf_path, _manifest_xhtml_hrefs, _parse_opf
from ..ingest.epub_reader import read_epub
from ..ingest.epub_toc import parse_toc_entries
from ..markup.anchors import resolve_epub_href
from .links import anchors, references
from .links import links as member_links
from .navigation import check_navigation, create_navigation, edit_toc
from .text import bindings, tag

EPUB_MIMETYPE = b"application/epub+zip"


def _parse(data: bytes):
    parser = xml.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    try:
        return xml.fromstring(data, parser)
    except xml.XMLSyntaxError as exc:
        raise ValueError(f"Invalid XML at line {exc.lineno}: {exc.msg}") from None


def _nodes(tree):
    return [el for el in tree.iter() if isinstance(el.tag, str)]


def _index(archive: ZipFile) -> tuple[str, list[str], list[str], list[str]]:
    names = archive.namelist()
    if len(names) != len(set(names)):
        raise ValueError("Duplicate EPUB archive members")
    opf = _find_opf_path(archive)
    _, spine, toc = _parse_opf(archive, opf)
    members = list(dict.fromkeys([opf, *toc, *_manifest_xhtml_hrefs(archive, opf)]))
    return opf, spine, toc, members


def inspect_epub(path: str, resource: str | None = None, *, content: bool = False) -> dict:
    """Collect optional SDK views while checking links; retain no XML trees."""
    with ZipFile(path) as archive:
        opf, spine, toc, members = _index(archive)
        if resource is not None:
            if resource not in members:
                raise ValueError("Unknown EPUB text resource")
            rows = []
            nodes = _nodes(_parse(archive.read(resource)))
            indices = {el: i for i, el in enumerate(nodes)}
            for index, el in enumerate(nodes):
                if (
                    (el.text or "").strip()
                    or (el.tail or "").strip()
                    or anchors(el)
                    or el.get("href")
                    or el.get("src")
                ):
                    rows.append(
                        {
                            "node": index,
                            "tag": xml.QName(el).localname,
                            "text": el.text,
                            "tail": el.tail,
                            "parent": indices.get(el.getparent()),
                            "children": [indices[c] for c in el if c in indices],
                            "attributes": dict(el.attrib),
                            **{k: el.get(k) for k in ("id", "href", "src")},
                        }
                    )
            return {
                "resource": resource,
                "total": len(rows),
                "nodes": rows,
            }
        names = set(archive.namelist())
        ids = defaultdict(set)
        links = []
        issues = []
        pages = {}
        text = []
        references_by_node = []
        metadata = {}
        for member in dict.fromkeys([*spine, *members]):
            if member not in names:
                issues.append({"resource": member, "issue": "missing_resource"})
                continue
            try:
                nodes = _nodes(_parse(archive.read(member)))
            except ValueError:
                issues.append({"resource": member, "issue": "invalid_xml"})
                continue
            if content:
                text.extend(bindings(member, nodes, opf=member == opf))
                references_by_node.extend(member_links(member, nodes))
                if member == opf:
                    for el in nodes[0].findall("{*}metadata/*"):
                        if isinstance(el.tag, str) and tag(el) in ("title", "language"):
                            metadata.setdefault(tag(el), "".join(el.itertext()).strip())
            for index, el in enumerate(nodes):
                if tag(el) == "title" and member in spine:
                    pages[member] = {"node": index, "title": el.text}
                for name in anchors(el):
                    if name in ids[member]:
                        issues.append({"resource": member, "issue": "duplicate_id", "id": name})
                    ids[member].add(name)
                for _, link in references(member, el):
                    if not link.external:
                        links.append((member, index, link))
        for member, index, link in links:
            if link.resource_href not in names or (
                link.fragment
                and link.resource_href in members
                and link.fragment not in ids[link.resource_href]
            ):
                issues.append(
                    {
                        "resource": member,
                        "node": index,
                        "issue": "broken_link",
                        "href": link.raw_href,
                    }
                )
        entries = parse_toc_entries(archive, toc)
        return {
            "opf": opf,
            **(
                {
                    "bindings": text,
                    "links": references_by_node,
                    "metadata": metadata,
                    "anchors": ids,
                }
                if content
                else {}
            ),
            "resources": members,
            "spine": spine,
            "toc_paths": toc,
            "page_titles": pages,
            "navigation": entries,
            "issues": issues,
        }


def patch_members(path: str, operations: list[dict]) -> dict[str, bytes]:
    """Build replacement images without changing the original archive."""
    trees = {}
    indexed_nodes = {}
    toc_edits = [edit for edit in operations if "op" in edit]
    with ZipFile(path) as archive:
        opf, spine, paths, members = _index(archive)
        if toc_edits:
            reserved = {opf, *paths}
            if any(edit.get("resource") in reserved for edit in operations):
                raise ValueError("Use a separate revision for XML edits to the OPF or TOC files")
            navigation = {name: _parse(archive.read(name)) for name in paths}
            if not paths and toc_edits[0]["op"] == "toc.replace":
                package = _parse(archive.read(opf))
                navigation = create_navigation(opf, package, set(archive.namelist()))
                trees[opf] = package
            available = set(spine).intersection(archive.namelist())
            edit_toc(navigation, parse_toc_entries(archive, paths), toc_edits, available)
            trees.update(navigation)
        for edit in operations:
            if "op" in edit:
                continue
            member = edit["resource"]
            if member not in members:
                raise ValueError("Only declared EPUB text resources can be changed")
            if member not in indexed_nodes:
                trees[member] = _parse(archive.read(member))
                indexed_nodes[member] = _nodes(trees[member])
            nodes = indexed_nodes[member]
            attr, index = edit["field"], edit["node"]
            if not 0 <= index < len(nodes):
                raise ValueError("Unknown EPUB node")
            node = nodes[index]
            old = getattr(node, attr) if attr in ("text", "tail") else node.get(attr)
            if old != edit["expected"]:
                raise ValueError("EPUB edit does not match the expected value")
            if attr in ("text", "tail"):
                owner = node if attr == "text" else node.getparent()
                if owner is None or tag(owner) in {"script", "style"}:
                    raise ValueError("Script and style edits are not supported")
                setattr(node, attr, edit["value"])
            elif attr in ("href", "src"):
                link = resolve_epub_href(member, edit["value"])
                if link.external or link.resource_href not in archive.namelist():
                    raise ValueError("Replacement links must point inside the EPUB")
                node.set(attr, edit["value"])
            else:
                raise ValueError("Unsupported EPUB field")
        return {
            key: xml.tostring(tree.getroottree(), encoding="UTF-8", xml_declaration=True)
            for key, tree in trees.items()
        }


def render_epub(path: str, overrides: dict[str, bytes], output: str) -> str:
    with ZipFile(path) as source, ZipFile(output, "w") as result:
        result.writestr("mimetype", EPUB_MIMETYPE, compress_type=ZIP_STORED)
        for member in source.infolist():
            if member.filename == "mimetype":
                continue
            if member.filename in overrides:
                result.writestr(copy(member), overrides[member.filename])
            else:
                with source.open(member) as original, result.open(copy(member), "w") as target:
                    copyfileobj(original, target)
        for name in sorted(overrides.keys() - set(source.namelist())):
            if "\\" in name or ":" in name or any(p in ("", ".", "..") for p in name.split("/")):
                raise ValueError("Invalid new EPUB member path")
            result.writestr(name, overrides[name], compress_type=ZIP_DEFLATED)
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

        check_navigation(after["toc_paths"], after["navigation"], doc.meta["toc_entries"])
        result["navigation_before"] = before["navigation"]
        result["navigation"] = after["navigation"]
    return result
