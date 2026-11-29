# Read documents and write editions

Use `wenyi_core.sdk` to read a source file, work on selected passages, and write
an edition without starting a book workflow or opening project state. After
[installing Core](../python-sdk.md#install-core), run these snippets in order in
one Python session. They use temporary files and need no API keys.
There are no model or PDF service calls. On first use, token counting may
download the static `cl100k_base` vocabulary. For an offline run, point
`TIKTOKEN_CACHE_DIR` at a cache populated earlier by `tiktoken`.

## Parse with a built-in reader

`parse_book` selects a built-in reader by file extension. The result keeps the
rich document, source path, and SHA-256 together. Treat `book.document` as read-only.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from wenyi_core.config import Config
from wenyi_core.sdk.documents import parse_book

workspace = TemporaryDirectory()
root = Path(workspace.name)
config = Config(source_lang="en", target_lang="zh")
source = root / "tides.html"
html = (
    '<!doctype html><html lang="en"><head><title>Tides</title></head>'
    '<body><article id="tides"><p>The tide turned.</p>'
    '<p>The boats left.</p></article></body></html>'
)
source.write_text(html, encoding="utf-8")
book = parse_book(source, config)
assert book.source_path == source and book.document.fmt == "html"
```

Built-in readers cover TXT, Markdown, FB2, HTML/XHTML, EPUB, DOCX, and PDF.
PDF is the exception to local parsing: the built-in PDF reader requires an
explicit `cache_dir`. With MinerU, a cached `<cache_dir>/<source_sha256>/converted.epub`
can be read offline; a cache miss requires MinerU. BabelDOC extraction uses an
external bridge and creates a layout session. See [PDF backends](../../reference/formats.md#pdf).
Keep the `ParsedBook` for MinerU input, even for a reflowed edition: a bare
`Document` lacks the cache location needed to protect the derived EPUB from replacement.

## Check template compatibility before doing paid work

If you need to reuse the source layout, decide the output path now. `check_backfill`
checks the mapping, source identity and file hashes, and destination compatibility.
It does not render, write a file, or contact a BabelDOC bridge to check its session.

```python
from wenyi_core.sdk.editions import check_backfill

filled_path = root / "tides.filled.html"
check_backfill(book, filled_path, format="html")
assert not filled_path.exists()
```

No compatible mapping? Use `render_book` for a new edition instead. Backfill
does not silently fall back to generation.

## Select passages and merge candidate targets

`book.passages()` projects nonblank segments into ordered `Passage` values.
Use the opaque IDs as returned, not the source text or positions in the batch.
For example, supply a draft for just the first passage:

```python
from wenyi_core.sdk.steps import apply_step

passages = book.passages()
first = passages[0]
candidates = apply_step(
    passages, lambda rows: {rows[0].id: "潮水转向了。"}, only=first.id
)
revised = book.with_passages(p for p in candidates if p.id == first.id)
assert [p.target for p in revised.passages()] == ["潮水转向了。", None]
assert book.passages() == passages
```

`apply_step` returns the whole batch, including unselected passages. Pass the
whole result or only the candidates you accept to `with_passages`. It merges
targets by ID without changing the original book, order, or template metadata.
Duplicate or foreign IDs and changes to source text are rejected. `None` is
pending; `""` is an intentional blank target, even if a writer falls back to source.

## Split during parsing; batch after parsing

Segmentation sets the units of work and can change passage IDs. Built-in readers
use `config.segment.max_tokens_per_segment` where applicable; custom readers keep
their own boundaries unless you supply `segmenter=`. A segmenter takes one
nonblank source string and returns ordered, nonblank slices that join back to
exactly that string. Keep spaces and punctuation. Return `(text,)` to leave a
segment intact. Layout-bound BabelDOC input does not allow custom splitting.

```python
def split_once(text: str) -> tuple[str, ...]:
    head, separator, rest = text.partition(". ")
    return (head + separator, rest) if separator and rest.strip() else (text,)

text_path = root / "tides.txt"
text_path.write_text("The tide turned. The boats left.", encoding="utf-8")
split_book = parse_book(text_path, config, segmenter=split_once)
assert [p.source for p in split_book.passages()] == ["The tide turned. ", "The boats left."]
```

Batching only groups existing passages. The default packs adjacent passages by
estimated source tokens, leaving an oversized passage alone; it does not budget
the full model request. To supply preceding translations, call `recent_context`
on earlier passages in book order. It skips blank targets and stops at a pending
one rather than reaching further back.

```python
from wenyi_core.sdk.batches import batch_passages, recent_context

batches = batch_passages(revised.passages(), max_tokens=1)  # Tiny budget for this example.
assert len(batches) == 2
context_for_second_batch = recent_context(batches[0], max_tokens=64)
assert context_for_second_batch == "潮水转向了。"
```

For your own batching policy, pass a callable that accepts the passages and
budget. It must return nonempty groups covering every passage in order, unchanged.

```python
def one_per_batch(rows, _max_tokens):
    return ((row,) for row in rows)

batches = batch_passages(revised.passages(), max_tokens=256, batcher=one_per_batch)
assert [len(batch) for batch in batches] == [1, 1]
```

## Backfill with a built-in writer

`backfill_book` reuses a compatible format: EPUB and HTML use the source template,
and DOCX reconstructs supported structures rather than exactly round-tripping
the Word package. MinerU can backfill its derived EPUB, not the original PDF pages.
Native PDF output requires the saved BabelDOC mapping and uses the matching
session on the bridge. Keep the original source and any derived template: backfill
checks their recorded hashes, including before publishing.

```python
from wenyi_core.sdk.editions import backfill_book

backfill_book(
    revised, filled_path, bilingual=True, order="source_first", preserve_source_style=True
)
assert 'id="tides"' in filled_path.read_text(encoding="utf-8")
assert source.read_text(encoding="utf-8") == html
```

Native writers infer the format from the destination suffix; if you pass
`format=`, it must match. Output is monolingual by default. Use `bilingual=True`
to pair source and target, `order="source_first"` to reverse the default
target-first order, and `preserve_source_style=True` where the writer supports
original source styling. EPUB also accepts `about_page=False`.

**Choose an explicit destination you are willing to replace.** Both
`backfill_book` and `render_book` atomically replace an existing output on
success. There is no `overwrite=` option or automatic renaming, and preflight is
not a collision check. The original source, derived template, and their file
aliases are not valid destinations.

## Generate a new edition

Use `render_book` on a `ParsedBook` or `Document` for new TXT, Markdown, HTML,
EPUB, or DOCX output. It reflows chapter headings and text without reading the
original template or copying its media, layout, or package. It cannot generate
a native PDF.

```python
from wenyi_core.sdk.editions import render_book

generated = render_book(revised, root / "tides.md", format="markdown")
assert "潮水转向了。" in generated.read_text(encoding="utf-8")
```

### Set the edition's language metadata

Both built-in export paths accept a `language_pack`. Select a pack-local variant
with `source=` or `target=`; it must match the execution base stored in the book
and does not translate or change draft text. The target variant supplies the
language tag by default. For an exact direction, `ExportLanguage` can override
that tag for EPUB/HTML, choose the EPUB about-page locale (`en` or `zh`), or set
the native DOCX target font (`""` disables the packaged font override).

```python
from zipfile import ZipFile

from wenyi_core.sdk.languages import DirectionPolicy, ExportLanguage, LanguagePack, LanguageVariant

pack = LanguagePack(
    "Singapore edition",
    variants=(
        LanguageVariant("zh-Hans-SG", base="zh", label="Singapore Chinese", inherit_rules=True),
    ),
    directions={
        ("en", "zh-Hans-SG"): DirectionPolicy(
            export=ExportLanguage(language_tag="zh-SG", about_locale="en")
        ),
    },
)
epub = render_book(revised, root / "tides.epub", language_pack=pack, target="zh-Hans-SG")
with ZipFile(epub) as archive:
    package = next(name for name in archive.namelist() if name.endswith(".opf"))
    assert b">zh-SG</" in archive.read(package)
```

## Write your own edition format

Pass `writer=` to `render_book` to generate your own format. The writer receives
an `EditionSnapshot` with chapter text, languages, and presentation options, but
no source path or template mapping. Write one regular file to the supplied
temporary path; the SDK publishes that file only, not any sidecar files. Use only
trusted callbacks: they run as Python code in your process, not in a sandbox.

```python
import json

from wenyi_core.sdk.editions import EditionSnapshot

def write_json(edition: EditionSnapshot, output: Path) -> None:
    rows = [{"id": p.id, "source": p.source, "target": p.target} for p in edition.passages]
    output.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

json_path = render_book(revised, root / "tides.json", writer=write_json)
assert json.loads(json_path.read_text(encoding="utf-8"))[0]["target"] == "潮水转向了。"
```

A custom writer or backfiller chooses its own format and language handling.
Do not pass `format=`, `language_pack=`, `source=`, or `target=` with either callback.
Presentation flags are available on the snapshot for the callback to interpret.

## Add a custom reader and its backfiller

Pass `reader=` for files that need a different parser. This reader gives every
nonblank XML paragraph a stable locator and returns the locator tuple alongside
the `Document`. Use a versioned `mapping_format` you own. A reader that only
needs generation can return `ReadResult(document)` without a mapping.

```python
from xml.etree import ElementTree as ET

from wenyi_core.models.document import Chapter, Document, Segment
from wenyi_core.sdk.documents import ReadRequest, ReadResult

XML_MAPPING = "example:xml@1"

def read_xml(request: ReadRequest) -> ReadResult:
    tree = ET.parse(request.source_path).getroot()
    nodes = [p for p in tree.findall("p") if (p.text or "").strip()]
    locators = tuple(p.attrib["id"] for p in nodes)
    if len(set(locators)) != len(locators):
        raise ValueError("Expected unique paragraph IDs")
    segments = [
        Segment(index=i, source=p.text or "", anchor=locators[i])
        for i, p in enumerate(nodes)
    ]
    document = Document(
        title="Notes",
        fmt="xml",
        source_lang=request.source_lang,
        target_lang=request.target_lang,
        chapters=[Chapter(index=0, segments=segments)],
    )
    return ReadResult(document, mapping_format=XML_MAPPING, mapping=locators)

xml_path = root / "notes.xml"
xml_path.write_text('<doc><p id="a">Hello.</p><p id="b">Hello.</p></doc>', encoding="utf-8")
xml_book = parse_book(xml_path, config, reader=read_xml)
a, b = xml_book.passages()
assert a.source == b.source and a.id != b.id
```

The backfiller receives verified original bytes and a read-only snapshot of the
plain mapping data. The SDK requires the exact `mapping_format` and verifies
source identity; it does not know what the locators mean. Check their type and
match them to the template yourself. This callback produces a monolingual XML file:

```python
from dataclasses import replace

from wenyi_core.sdk.editions import BackfillSnapshot

def fill_xml(snapshot: BackfillSnapshot, output: Path) -> None:
    locators = snapshot.mapping
    if not isinstance(locators, tuple) or not all(isinstance(x, str) for x in locators):
        raise ValueError("Expected an ordered tuple of XML paragraph IDs")
    tree = ET.fromstring(snapshot.template)
    nodes = {p.attrib["id"]: p for p in tree.findall("p")}
    for locator, passage in zip(locators, snapshot.edition.passages, strict=True):
        node = nodes[locator]
        if node.text != passage.source:
            raise ValueError(f"Source text changed at {locator}")
        if passage.target is not None:
            node.text = passage.target
    ET.ElementTree(tree).write(output, encoding="utf-8", xml_declaration=True)

xml_output = root / "notes.filled.xml"
check_backfill(xml_book, xml_output, backfiller=fill_xml, mapping_format=XML_MAPPING)
updated_xml = xml_book.with_passages([replace(b, target="你好。")])
backfill_book(updated_xml, xml_output, backfiller=fill_xml, mapping_format=XML_MAPPING)
assert [p.text for p in ET.parse(xml_output).getroot()] == ["Hello.", "你好。"]
```

The locator tuple follows the reader's passage order. If you also supply a custom
segmenter, your backfiller must account for the resulting continuations rather
than assume one passage per XML element.

## Replace just one adapter

### Built-in reader, custom backfiller

When the built-in reader provides a backfill mapping, pass its exact
`mapping_format=` to `backfill_book` with your callback. The callback receives
verified template bytes and a read-only `NativeBackfillMapping`. Each slot in
passage order has a passage ID, a logical position, a continuation flag, and any
format-specific anchor or resource information. HTML anchors are reader-assigned;
do not assume they are literal element IDs in the source.

This callback is deliberately limited to the two plain paragraphs of `tides.html`
above. It does not implement generic HTML backfill:

```python
from bs4 import BeautifulSoup
from wenyi_core.sdk.editions import NativeBackfillMapping

def fill_plain_html(snapshot: BackfillSnapshot, output: Path) -> None:
    mapping = snapshot.mapping
    if not isinstance(mapping, NativeBackfillMapping):
        raise ValueError("Expected a native mapping")
    page = BeautifulSoup(snapshot.template, "html.parser")
    paragraphs = page.select("#tides > p")
    for slot, passage, paragraph in zip(
        mapping.slots, snapshot.edition.passages, paragraphs, strict=True
    ):
        if slot.passage_id != passage.id or slot.continuation:
            raise ValueError("Expected one passage per paragraph")
        if paragraph.get_text() != passage.source:
            raise ValueError("Paragraph does not match its passage")
        if passage.target is not None:
            paragraph.string = passage.target
    output.write_text(str(page), encoding="utf-8")

custom_output = backfill_book(
    revised, root / "tides.custom.html",
    backfiller=fill_plain_html, mapping_format="wenyi:html@1",
)
assert "潮水转向了。" in custom_output.read_text(encoding="utf-8")
```

For MinerU, the snapshot's template bytes are from the derived EPUB; its source
hash still identifies the original PDF. A callback that uses a BabelDOC session
is responsible for its own bridge calls.

### Compatible custom reader, built-in backfiller

Declaring a built-in schema is not sufficient on its own: the returned document
must retain the native template metadata and matching source layout. Here the
reader asks Core's HTML parser to group the text as one chapter while preserving
the native anchors and parsing policy. `check_backfill` validates that mapping
against the source file before writing:

```python
from wenyi_core.ingest.html_reader import read_html

def read_as_one_chapter(request: ReadRequest) -> ReadResult:
    document = read_html(
        str(request.source_path), request.source_lang, request.target_lang, chapter_tags=None
    )
    return ReadResult(document, mapping_format="wenyi:html@1")

custom_book = parse_book(source, config, reader=read_as_one_chapter)
native_output = root / "tides.custom-read.html"
check_backfill(custom_book, native_output)
first = custom_book.passages()[0]
custom_draft = custom_book.with_passages([replace(first, target="潮水转向了。")])
backfill_book(custom_draft, native_output)
assert "潮水转向了。" in native_output.read_text(encoding="utf-8")
```

Complete offline programs: [split and edit a document](../../../examples/sdk/split_document.py),
[write native and generated editions](../../../examples/sdk/write_editions.py), and
[read and backfill bilingual XML](../../../examples/sdk/read_document.py).
