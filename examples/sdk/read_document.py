"""Run an offline, bilingual round trip with a custom XML reader and backfiller."""

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast
from xml.etree import ElementTree as ET

from wenyi_core.config import Config
from wenyi_core.models.document import Chapter, Document, Segment
from wenyi_core.sdk.documents import ReadRequest, ReadResult, parse_book
from wenyi_core.sdk.editions import BackfillSnapshot, backfill_book
from wenyi_core.sdk.steps import apply_step

MAPPING_FORMAT = "example:xml@1"


def read_xml(request: ReadRequest) -> ReadResult:
    nodes = ET.parse(request.source_path).getroot().findall("p")
    node_ids = tuple(node.attrib["id"] for node in nodes)
    if len(node_ids) != len(set(node_ids)):
        raise ValueError("The source XML must give each paragraph a unique locator")
    segments = [
        Segment(index=i, source=node.text or "", anchor=node.attrib["id"])
        for i, node in enumerate(nodes)
    ]
    document = Document(
        fmt="xml",
        source_lang=request.source_lang,
        target_lang=request.target_lang,
        chapters=[Chapter(index=0, segments=segments)],
    )
    return ReadResult(document, MAPPING_FORMAT, node_ids)


def write_xml(snapshot: BackfillSnapshot, path: Path) -> None:
    root = ET.fromstring(snapshot.template)
    nodes = {node.attrib["id"]: node for node in root.findall("p")}
    node_ids = cast(tuple[str, ...], snapshot.mapping)
    edition = snapshot.edition
    for node_id, passage in zip(node_ids, edition.passages, strict=True):
        node = nodes[node_id]
        if node.text != passage.source:
            raise ValueError(f"Source text changed at {node_id}")
        if passage.target is None:
            continue
        if not edition.bilingual:
            node.text = passage.target
            continue
        node.text = None
        pair = [("source", passage.source), ("target", passage.target)]
        if edition.order == "target_first":
            pair.reverse()
        for tag, text in pair:
            ET.SubElement(node, tag).text = text
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


with TemporaryDirectory() as directory:
    source, output = (Path(directory) / name for name in ("input.xml", "bilingual.xml"))
    source.write_text('<doc><p id="a">Hello.</p><p id="b">Hello.</p></doc>', encoding="utf-8")
    book = parse_book(source, Config(source_lang="en", target_lang="zh"), reader=read_xml)
    first, second = passages = book.passages()
    assert first.source == second.source and first.id != second.id
    edited = apply_step(passages, lambda selected: {selected[0].id: "你好。"}, only=second.id)
    backfill_book(
        book.with_passages(edited),
        output,
        backfiller=write_xml,
        mapping_format=MAPPING_FORMAT,
        bilingual=True,
    )
    result = ET.parse(output).getroot()
    assert result.findtext("p[@id='a']") == "Hello."
    assert result.findtext("p[@id='b']/source") == "Hello."
    assert result.findtext("p[@id='b']/target") == "你好。"
