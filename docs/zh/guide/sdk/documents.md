# 读取文档与输出版本

使用 `wenyi_core.sdk` 读取源文件、处理选定的文本段落并写出版本，不必启动整书翻译流程
或打开项目状态。[安装 Core](../python-sdk.md#安装-core) 后，在同一个 Python 会话中按顺序运行下列
代码。示例只在临时目录中读写构造的数据，不需要 API 密钥，也不会调用模型或 PDF 服务。
首次计算 token 数时可能需要下载静态词表 `cl100k_base`。要完全离线运行，请把
`TIKTOKEN_CACHE_DIR` 指向 `tiktoken` 已填充的缓存目录。

## 用内置读取器解析

`parse_book` 按文件扩展名选择内置读取器。解析结果保存了包含结构信息的文档、源文件
路径和 SHA-256。请把 `book.document` 当作只读数据使用。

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

内置读取器支持 TXT、Markdown、FB2、HTML/XHTML、EPUB、DOCX 和 PDF。
PDF 是本地解析的例外：用内置读取器解析 PDF 时，必须显式传入 `cache_dir`。
MinerU 可以离线读取已缓存的 `<cache_dir>/<source_sha256>/converted.epub`，缓存缺失时则需要调用
MinerU 服务。BabelDOC 通过外部桥接服务提取内容并创建版式会话。详见
[PDF 后端](../../reference/formats.md#pdf)。
MinerU 输入即使只需要重新排版，也应保留并传入 `ParsedBook`。
裸 `Document` 缺少缓存位置，无法校验目标不是要保护的派生 EPUB。

## 付费处理前检查模板兼容性

如果需要复用原文版式，先选定输出路径。`check_backfill` 会检查映射、源文身份、文件哈希
和输出路径兼容性。它不会渲染、写文件，也不会联系 BabelDOC 桥接服务来检查会话。

```python
from wenyi_core.sdk.editions import check_backfill

filled_path = root / "tides.filled.html"
check_backfill(book, filled_path, format="html")
assert not filled_path.exists()
```

没有兼容映射时，用 `render_book` 生成新版本。回填不会自动改为生成。

## 选定段落并合并候选译文

`book.passages()` 把非空白片段投影为按原文顺序排列的 `Passage`。直接使用返回的 ID，
不要用原文或批内位置代替。比如，只为第一段提供初稿：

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

`apply_step` 返回整批段落，包括未选中的段落。可以把整批或仅采纳的候选交给
`with_passages`。它按 ID 合并译文，不修改原书、原有顺序或模板元数据。重复 ID、
不属于该书的 ID 和改过的原文都会报错。`None` 表示待译，`""` 表示有意留空的译文，
即使写入器选择回退显示原文。

## 解析时切分，解析后分批

切分决定处理单元，可能改变段落 ID。内置读取器在适用时使用
`config.segment.max_tokens_per_segment`；自定义读取器默认保留自己的边界，除非传入
`segmenter=`。切分函数每次接收一段非空白原文，返回按顺序排列的非空白片段；拼接后
必须与原文完全一致。保留空格和标点。不需要切分时返回 `(text,)`。绑定版式的 BabelDOC
输入不支持自定义切分。

```python
def split_once(text: str) -> tuple[str, ...]:
    head, separator, rest = text.partition(". ")
    return (head + separator, rest) if separator and rest.strip() else (text,)

text_path = root / "tides.txt"
text_path.write_text("The tide turned. The boats left.", encoding="utf-8")
split_book = parse_book(text_path, config, segmenter=split_once)
assert [p.source for p in split_book.passages()] == ["The tide turned. ", "The boats left."]
```

分批只给已有段落分组。默认按原文的估算 token 数把相邻段落分到一批；单段超出预算时独占
一批。这个预算不包含完整模型请求的开销。需要前文译文时，把之前的段落按书中的顺序传给
`recent_context`。它跳过空白译文，遇到待译段落就停止，不再往前取。

```python
from wenyi_core.sdk.batches import batch_passages, recent_context

batches = batch_passages(revised.passages(), max_tokens=1)  # Tiny budget for this example.
assert len(batches) == 2
context_for_second_batch = recent_context(batches[0], max_tokens=64)
assert context_for_second_batch == "潮水转向了。"
```

要自定义分批策略，传入一个接收段落和预算的函数。它返回的各批都必须非空，且合并后
包含全部段落，内容和顺序均保持不变。

```python
def one_per_batch(rows, _max_tokens):
    return ((row,) for row in rows)

batches = batch_passages(revised.passages(), max_tokens=256, batcher=one_per_batch)
assert [len(batch) for batch in batches] == [1, 1]
```

## 用内置写入器回填模板

`backfill_book` 复用兼容的格式：EPUB 和 HTML 使用原文模板；DOCX 重建受支持的结构，
不会原样重现整个 Word 文档包。MinerU 只能回填派生的 EPUB，不能回填 PDF 原页。
内置 PDF 输出需要已保存的 BabelDOC 映射，并会访问原有桥接会话。保留原文件及其派生
模板：回填会核对记录的哈希，发布前还会再次核对。

```python
from wenyi_core.sdk.editions import backfill_book

backfill_book(
    revised, filled_path, bilingual=True, order="source_first", preserve_source_style=True
)
assert 'id="tides"' in filled_path.read_text(encoding="utf-8")
assert source.read_text(encoding="utf-8") == html
```

内置写入器按输出路径的后缀选择格式；显式传入 `format=` 时，必须和后缀一致。
默认输出单语版本。用 `bilingual=True` 配对原文和译文，用 `order="source_first"` 把
默认的译文在前改为原文在前。如果写入器支持保留原文样式，可传入
`preserve_source_style=True`。EPUB 还支持用 `about_page=False` 关闭关于页。

**请明确选择允许被覆盖的输出路径。** `backfill_book` 和 `render_book` 都会在成功时
原子替换已有输出。没有 `overwrite=` 参数，也不会自动改名，预检不检查同名输出。
不能把原文或派生模板作为输出路径，也不能使用指向这些文件的其他路径。

## 生成新版本

要生成新的 TXT、Markdown、HTML、EPUB 或 DOCX，向 `render_book` 传入 `ParsedBook`
或 `Document`。它用章节标题和正文重新排版，不读取原模板，也不复制媒体、版式或文档包。
内置生成器不能生成 PDF。

```python
from wenyi_core.sdk.editions import render_book

generated = render_book(revised, root / "tides.md", format="markdown")
assert "潮水转向了。" in generated.read_text(encoding="utf-8")
```

### 设置输出版本的语言元数据

两个内置输出入口都接受 `language_pack`。用 `source=` 或 `target=` 选择语言包中的变体；
变体的基础语言必须和书中记录的语言一致，不会触发翻译，也不会改动初稿。默认用目标语
变体的标签标记输出语言。还可以针对一个确切的翻译方向，用 `ExportLanguage` 覆盖
EPUB/HTML 的语言标签、选择 EPUB 关于页的语言（`en` 或 `zh`），或指定内置 DOCX 的
译文字体（`""` 禁用内置的字体覆盖）。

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

## 编写自定义格式的写入器

向 `render_book` 传入 `writer=` 来生成自己的格式。写入器接收 `EditionSnapshot`，
其中有章节文本、语言和展示选项，没有源文件路径或模板映射。向提供的临时路径写入一个
普通文件；SDK 只发布该文件，不发布伴随文件。只使用可信回调：它们作为 Python 代码在
当前进程中运行，没有沙箱隔离。

```python
import json

from wenyi_core.sdk.editions import EditionSnapshot

def write_json(edition: EditionSnapshot, output: Path) -> None:
    rows = [{"id": p.id, "source": p.source, "target": p.target} for p in edition.passages]
    output.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

json_path = render_book(revised, root / "tides.json", writer=write_json)
assert json.loads(json_path.read_text(encoding="utf-8"))[0]["target"] == "潮水转向了。"
```

自定义写入器和回填器自行决定格式和语言处理方式，不能和 `format=`、`language_pack=`、
`source=` 或 `target=` 一同传入。回调可自行解释快照中的展示选项。

## 添加自定义读取器和配套回填器

用 `reader=` 接入自己的解析器。下面的读取器为每个非空白 XML 段落保存一个稳定定位符，
把定位符元组和 `Document` 一起返回。请为映射使用自己定义的、带版本的 `mapping_format`。
如果只需生成新版本，可以返回不带映射的 `ReadResult(document)`。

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

回填器接收校验过的原始字节和普通映射数据的只读快照。SDK 要求 `mapping_format` 完全
匹配，并校验源文身份，但不会解释定位符。回填器需要自行检查定位符的类型和相应的模板
位置。以下回调写出单语 XML 文件：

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

定位符元组遵循读取器输出的段落顺序。如果同时使用自定义切分函数，回填器还需要处理
切分出来的续段，不能假定每个 XML 元素只对应一个段落。

## 只替换一侧适配器

### 内置读取器搭配自定义回填器

当内置读取器提供回填映射时，调用 `backfill_book` 时传入与读取结果完全一致的
`mapping_format=`。回调接收经过校验的模板字节和只读的 `NativeBackfillMapping`。
映射槽位按段落顺序排列，记录段落 ID、逻辑位置、是否为续段，以及适用的格式专属锚点
或资源信息。HTML 锚点由读取器分配，不一定就是源文件中的元素 ID。

以下回调只适用于上文 `tides.html` 的两个纯文本段落，并不是通用的 HTML 回填器：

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

对于 MinerU，快照中的模板字节来自派生 EPUB，源文件哈希仍对应原始 PDF。
回调如果要使用 BabelDOC 的会话，需要自行调用桥接服务。

### 兼容的自定义读取器搭配内置回填器

仅声明内置映射格式还不够，返回的文档必须保留原生模板元数据，且布局须与源文一致。
下例让 Core 的 HTML 解析器把正文归为一章，同时保留原生锚点和解析规则。
`check_backfill` 会在写入前根据源文件校验映射：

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

完整离线程序：[切分并编辑文档](../../../../examples/sdk/split_document.py)、
[回填和生成输出版本](../../../../examples/sdk/write_editions.py)、
[读取并回填双语 XML](../../../../examples/sdk/read_document.py)。
