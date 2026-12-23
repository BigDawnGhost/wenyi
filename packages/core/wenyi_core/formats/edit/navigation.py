"""Edit one logical outline and project it into each declared navigation document."""

from __future__ import annotations

import posixpath
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import lxml.etree as xml

from ..markup.anchors import resolve_epub_href

_OPS = "http://www.idpf.org/2007/ops"
_EPUB_TYPE = f"{{{_OPS}}}type"
_XHTML = "http://www.w3.org/1999/xhtml"
_NCX = "http://www.daisy.org/z3986/2005/ncx/"


@dataclass(eq=False)
class _Node:
    """An existing item keeps its base preorder index even when it moves."""

    parent: _Node | None = None
    original: int | None = None
    children: list[_Node] = field(default_factory=list)
    title: str | None = None
    resource: str | None = None
    fragment: str = ""

    def update(self, edit: dict, spine: set[str]) -> None:
        if edit.get("title") is not None:
            self.title = edit["title"]
        resource = edit.get("resource_href")
        if resource is not None:
            if (
                resource not in spine
                or "\\" in resource
                or ":" in resource
                or any(p in ("", ".", "..") for p in resource.split("/"))
            ):
                raise ValueError(f"TOC destination must be a spine resource: {resource}")
            self.resource = resource
            self.fragment = edit.get("fragment") or ""

    def insert(self, node: _Node, index: int | None = None) -> None:
        position = len(self.children) if index is None else index
        if position > len(self.children):
            raise ValueError("TOC index exceeds the number of siblings")
        self.children.insert(position, node)
        node.parent = self

    def href(self, path: str) -> str:
        if self.resource is None:
            raise ValueError("Missing TOC destination")
        relative = posixpath.relpath(self.resource, posixpath.dirname(path) or ".")
        suffix = "#" + quote(self.fragment, safe="") if self.fragment else ""
        return quote(relative) + suffix


def _shape(rows: list[dict]) -> list[tuple]:
    return [
        (
            r["parent_index"],
            r["resource_href"],
            r["fragment"],
            r["raw_href"] if r["external"] else None,
        )
        for r in rows
    ]


def _group_entries(paths: list[str], entries: list[dict]) -> dict[str, list[dict]]:
    by_path: dict[str, list[dict]] = {path: [] for path in paths}
    for entry in entries:
        by_path[entry["toc_path"]].append(entry)
    return by_path


def check_navigation(paths: list[str], entries: list[dict], native_entries: list[dict]) -> None:
    """Require every edited tree to survive both inspection and native ingestion."""
    inspected = _group_entries(paths, entries)
    native = _group_entries(paths, native_entries)
    signature = _shape(inspected[paths[0]]) if paths else []
    if not signature or any(
        _shape(inspected[path]) != signature or _shape(native[path]) != signature for path in paths
    ):
        raise ValueError("Wenyi could not reparse a consistent navigation tree")


def _outline(by_path: dict[str, list[dict]], edits: list[dict], spine: set[str]) -> _Node:
    root = _Node()
    nodes: list[_Node] = []
    ids: dict[str, _Node] = {}
    if edits[0]["op"] != "toc.replace":
        signature = None
        for rows in by_path.values():
            shape = _shape(rows)
            if signature is None:
                signature = shape
                for row in rows:
                    parent = row["parent_index"]
                    node = _Node(original=row["node_index"])
                    (root if parent is None else nodes[parent]).insert(node)
                    nodes.append(node)
            elif signature != shape:
                raise ValueError("Navigation trees disagree; provide an explicit toc.replace")
            for row, node in zip(rows, nodes):
                ids[row["entry_id"]] = node

    def lookup(key: str) -> _Node:
        node = ids.get(key)
        ancestor = node
        while ancestor is not None and ancestor is not root:
            ancestor = ancestor.parent
        if node is None or ancestor is None:
            raise ValueError(f"Unknown or removed TOC entry: {key}")
        return node

    def create(entry: dict) -> _Node:
        node = _Node()
        node.update(entry, spine)
        for child in entry.get("children", []):
            node.insert(create(child))
        return node

    for edit in edits:
        op = edit["op"]
        if op == "toc.replace":
            for entry in edit["entries"]:
                root.insert(create(entry))
            continue
        if op == "toc.insert":
            parent = lookup(edit["parent_id"]) if edit.get("parent_id") else root
            parent.insert(create(edit["entry"]), edit.get("index"))
            continue
        node = lookup(edit["entry_id"])
        if op == "toc.update":
            node.update(edit, spine)
            continue
        if node.parent is None:
            raise ValueError("Cannot detach the TOC root")
        if op == "toc.remove":
            if node.children and not edit.get("subtree"):
                raise ValueError("Removing a non-leaf requires subtree: true")
            node.parent.children.remove(node)
            node.parent = None
        elif op == "toc.move":
            parent = lookup(edit["parent_id"]) if edit["parent_id"] else root
            ancestor = parent
            while ancestor is not None:
                if ancestor is node:
                    raise ValueError("Cannot move a TOC entry under itself or its descendants")
                ancestor = ancestor.parent
            node.parent.children.remove(node)
            parent.insert(node, edit.get("index"))
        else:
            raise ValueError(f"Unknown TOC operation: {op}")
    if not root.children:
        raise ValueError("The TOC must retain at least one entry")
    return root


def _tag(parent, local: str) -> str:
    return xml.QName(xml.QName(parent).namespace, local).text


def _child(parent, local: str):
    return xml.SubElement(parent, _tag(parent, local))


def create_navigation(opf: str, package, names: set[str]) -> dict[str, Any]:
    """Supply missing navigation only for an explicit replacement in a book with none."""
    version = package.get("version", "").split(".")[0]
    manifest = package.find("{*}manifest")
    spine = package.find("{*}spine")
    if version not in {"2", "3"} or manifest is None or spine is None:
        raise ValueError("Creating navigation requires an EPUB 2 or 3 package, manifest and spine")
    identifiers = package.findall("{*}metadata/{*}identifier")
    uid = next(
        (e.text for e in identifiers if e.get("id") == package.get("unique-identifier")), None
    )
    title = package.findtext("{*}metadata/{*}title")
    if not uid or not title:
        raise ValueError("Creating navigation requires a book title and unique identifier")
    ids = set(package.xpath("//@id"))
    names.update(
        resolve_epub_href(opf, item.get("href", "")).resource_href
        for item in manifest.findall("{*}item")
    )

    def register(kind: str, extension: str, media: str) -> str:
        stem = "wenyi-" + kind
        directory = posixpath.dirname(opf)
        while stem in ids or posixpath.join(directory, stem + extension) in names:
            stem += "-new"
        member = stem + extension
        item = _child(manifest, "item")
        item.attrib.update({"id": stem, "href": member, "media-type": media})
        if kind == "nav":
            item.set("properties", "nav")
        else:
            spine.set("toc", stem)
        return posixpath.join(directory, member)

    documents = {}
    if version == "3":
        html = xml.Element(f"{{{_XHTML}}}html", nsmap={None: _XHTML, "epub": _OPS})
        _child(_child(html, "head"), "title").text = title
        nav = _child(_child(html, "body"), "nav")
        nav.set(_EPUB_TYPE, "toc")
        _child(nav, "ol")
        documents[register("nav", ".xhtml", "application/xhtml+xml")] = html
    ncx = xml.Element(f"{{{_NCX}}}ncx", nsmap={None: _NCX}, version="2005-1")
    head = _child(ncx, "head")
    for name, value in (
        ("uid", uid),
        ("depth", "1"),
        ("totalPageCount", "0"),
        ("maxPageNumber", "0"),
    ):
        _child(head, "meta").attrib.update({"name": f"dtb:{name}", "content": value})
    _child(_child(ncx, "docTitle"), "text").text = title
    _child(ncx, "navMap")
    documents[register("ncx", ".ncx", "application/x-dtbncx+xml")] = ncx
    return documents


def _container(tree, *, replace: bool):
    """Select only the contents list, never landmarks, page lists or body lists."""
    if xml.QName(tree).localname == "ncx":
        maps = tree.findall("{*}navMap")
        if not maps and replace:
            return _child(tree, "navMap"), True
        if len(maps) != 1:
            raise ValueError("Expected one NCX navMap")
        return maps[0], True
    navs = tree.findall(".//{*}nav")
    scopes = [
        n
        for n in navs
        if "toc" in (n.get(_EPUB_TYPE) or n.get("type", "")).split()
        or "doc-toc" in n.get("role", "").split()
    ]
    if (
        not scopes
        and len(navs) == 1
        and not any(navs[0].get(attr) for attr in (_EPUB_TYPE, "type", "role"))
    ):
        scopes = navs
    if not scopes and replace:
        body = tree.find("{*}body")
        if body is not None:
            nav = xml.SubElement(body, _tag(body, "nav"), nsmap={"epub": _OPS})
            nav.set(_EPUB_TYPE, "toc")
            body.insert(0, nav)
            return _child(nav, "ol"), False
    if len(scopes) != 1:
        raise ValueError("Cannot identify a unique NAV table of contents")
    if replace and "toc" not in scopes[0].get(_EPUB_TYPE, "").split():
        scopes[0].set(_EPUB_TYPE, "toc")
    lists = scopes[0].findall("{*}ol")
    if not lists and replace and scopes[0].find(".//{*}ol") is None:
        return _child(scopes[0], "ol"), False
    if len(lists) != 1:
        raise ValueError("Expected one direct NAV contents list")
    return lists[0], False


def _set_label(label, title: str) -> None:
    """Preserve a simple inline wrapper. Never silently flatten a rich label."""
    while len(label):
        if len(label) != 1 or (label.text or "").strip() or (label[0].tail or "").strip():
            raise ValueError("Cannot safely update a mixed-content TOC label")
        label = label[0]
        if not isinstance(label.tag, str) or xml.QName(label).localname not in (
            "span",
            "em",
            "strong",
            "b",
            "i",
        ):
            raise ValueError("Cannot safely update this TOC label")
    label.text = title


def _write_tree(path: str, tree, rows: list[dict], outline: _Node, *, replace: bool) -> None:
    container, ncx = _container(tree, replace=replace)
    item_tag = "navPoint" if ncx else "li"
    originals = []
    used_ids = set(tree.xpath("//@id"))

    def detach(parent) -> None:
        for item in parent.findall("{*}" + item_tag):
            if not replace:
                if len(originals) >= len(rows):
                    raise ValueError(
                        "TOC markup does not match the inspected entries; use toc.replace"
                    )
                row = rows[len(originals)]
                link = item.find("{*}content" if ncx else "{*}a")
                href = link.get("src" if ncx else "href", "") if link is not None else ""
                if href != row["raw_href"] or item.get("id", "") != row["node_id"]:
                    raise ValueError("TOC binding differs from inspection; use toc.replace")
                originals.append(item)
                if ncx:
                    detach(item)
                else:
                    lists = item.findall("{*}ol")
                    if len(lists) > 1:
                        raise ValueError("Ambiguous nested NAV lists")
                    if lists:
                        detach(lists[0])
            parent.remove(item)

    detach(container)
    if not replace and len(originals) != len(rows):
        raise ValueError("TOC markup does not match the inspected entries; use toc.replace")
    ordinal = 0
    depth = 0

    def append(parent, node: _Node, level: int) -> None:
        nonlocal ordinal, depth
        if level > 100:
            raise ValueError("TOC nesting exceeds 100 levels")
        ordinal += 1
        depth = max(depth, level)
        if node.original is None:
            item = _child(parent, item_tag)
            if ncx:
                _child(_child(item, "navLabel"), "text")
                _child(item, "content")
            else:
                _child(item, "a")
        else:
            item = originals[node.original]
            parent.append(item)
        if ncx:
            if not item.get("id"):
                name = f"wenyi-nav-{ordinal}"
                while name in used_ids:
                    name += "-new"
                used_ids.add(name)
                item.set("id", name)
            item.set("playOrder", str(ordinal))
            label = item.find("{*}navLabel/{*}text")
            link = item.find("{*}content")
        else:
            label = item.find("{*}a")
            if label is None:
                label = item.find("{*}span")
            link = label
        if label is None or link is None:
            raise ValueError("Incomplete TOC entry; provide an explicit toc.replace")
        if node.title is not None:
            _set_label(label, node.title)
        if node.resource is not None:
            if not ncx:
                link.tag = _tag(item, "a")
            link.set("src" if ncx else "href", node.href(path))
        nested = item if ncx else item.find("{*}ol")
        if node.children:
            if nested is None:
                nested = _child(item, "ol")
            for child in node.children:
                append(nested, child, level + 1)
        elif not ncx and nested is not None:
            item.remove(nested)

    for child in outline.children:
        append(container, child, 1)
    if ncx:
        for meta in tree.findall("{*}head/{*}meta"):
            if meta.get("name") == "dtb:depth":
                meta.set("content", str(depth))


def edit_toc(
    trees: dict[str, Any], entries: list[dict], edits: list[dict], spine: set[str]
) -> None:
    if not trees:
        raise ValueError("No declared EPUB navigation document")
    by_path = _group_entries(list(trees), entries)
    outline = _outline(by_path, edits, spine)
    for path, tree in trees.items():
        _write_tree(path, tree, by_path[path], outline, replace=edits[0]["op"] == "toc.replace")
