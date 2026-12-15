"""Consecutive body translation requests share a byte-identical prefix for provider caches.

Providers bill a cached prompt prefix at a fraction of normal input. Only the blocks that stay
the same for the whole book may come before the glossary, the glossary may only grow at its
end, and blocks that change per chapter or per batch must come after it.
"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile

from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.pipeline.orchestrator import Orchestrator
from wenyi_core.steps.agents import prompts

_CONTAINER = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""

_OPF = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">cache-prefix</dc:identifier>
    <dc:title>キャッシュ</dc:title>
    <dc:language>ja</dc:language>
  </metadata>
  <manifest>
    <item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch2" href="ch2.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine>
    <itemref idref="ch1"/>
    <itemref idref="ch2"/>
  </spine>
</package>
"""

_FORMULA = "<math><msup><mi>x</mi><mn>2</mn></msup></math>"

# Each chapter introduces new names, so extraction grows the glossary between batches.
_CHAPTERS = [
    (
        "第一章　出会い",
        [
            "綾小路は教室の窓際に座って、遠くの空をぼんやりと眺めていた。",
            "「おはよう、綾小路くん」と堀北が静かな声をかけてきた。",
            f"黒板には{_FORMULA}という式が書かれたまま残っていた。",
            "堀北は綾小路の隣に座り、ノートを開いて何かを書き始めた。",
            "綾小路は小さく頷いたが、結局何も言わなかった。",
            "チャイムが鳴ると、堀北は立ち上がって教室を出ていった。",
        ],
    ),
    (
        "第二章　放課後",
        [
            "放課後、須藤が屋上で綾小路を待っていた。風が強かった。",
            f"須藤は{_FORMULA}の意味がわからないと不満を言った。",
            "綾小路は堀北から聞いた説明をそのまま須藤に伝えた。",
            "須藤は腕を組んで、しばらく黙って空を見上げていた。",
            "やがて堀北も屋上に現れ、三人は並んで校庭を見下ろした。",
            "「明日も同じ時間に」と堀北が言い、二人は頷いた。",
        ],
    ),
]

# A model lists aliases in any order. Re-extracting a known term returns them reversed,
# which must not rewrite the term's line in the glossary.
_TERMS = {
    "綾小路": ("绫小路", "person", ["綾小路くん", "アヤ"]),
    "堀北": ("堀北", "person", ["堀北さん", "ホリ"]),
    "須藤": ("须藤", "person", ["須藤くん", "スド"]),
    "屋上": ("天台", "place", []),
}


def _write_epub(path) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as book:
        book.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        book.writestr("META-INF/container.xml", _CONTAINER)
        book.writestr("OEBPS/content.opf", _OPF)
        for number, (title, paragraphs) in enumerate(_CHAPTERS, 1):
            body = "".join(f"<p>{text}</p>\n" for text in paragraphs)
            book.writestr(
                f"OEBPS/ch{number}.xhtml",
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<html xmlns="http://www.w3.org/1999/xhtml">'
                f"<head><title>{title}</title></head>\n<body>\n<h1>{title}</h1>\n{body}</body></html>",
            )


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    end = text.find("\n\n", start)
    return text[start : end if end >= 0 else len(text)]


class _Model:
    """Answer every operation the translate workflow reaches, and nothing else."""

    def __init__(self) -> None:
        self.extracted: set[str] = set()
        self.reextracted: list[str] = []

    def __call__(self, messages, operation, json_mode):
        user = messages[-1]["content"]
        if operation == "analysis.style":
            return json.dumps(
                {"genre": "校园", "tone": "克制", "style_guide": "简洁。", "characters": []},
                ensure_ascii=False,
            )
        if operation == "synopsis.chapter":
            return "摘要" + hashlib.sha256(user.encode()).hexdigest()[:12]
        if operation == "synopsis.book":
            return "全书梗概。"
        if operation == "translation.title":
            count = len(re.findall(r"^\[\d+\]", user, re.MULTILINE))
            return json.dumps({"titles": [f"标题{i}" for i in range(count)]}, ensure_ascii=False)
        if operation == "translation.body":
            body = user.split("paragraphs to translate]", 1)[1].split("\n", 1)[1]
            body = body.split("\n\n[Following source paragraph]", 1)[0]
            items = re.split(r"^\[\d+\] ", body, flags=re.MULTILINE)[1:]
            # Keep protected-object markers, as a correct translation must.
            translations = ["译" + item.removesuffix("\n") for item in items]
            return json.dumps({"translations": translations}, ensure_ascii=False)
        if operation == "glossary.extract":
            terms = []
            for source, (target, kind, aliases) in _TERMS.items():
                if source not in user:
                    continue
                if source in self.extracted:
                    aliases = list(reversed(aliases))
                    self.reextracted.append(source)
                self.extracted.add(source)
                terms.append(
                    {
                        "source": source,
                        "target": target,
                        "type": kind,
                        "aliases": aliases,
                        "scope": "stable",
                    }
                )
            return json.dumps({"terms": terms}, ensure_ascii=False)
        if operation == "glossary.align_history":
            return json.dumps({"terms": []})
        raise AssertionError(f"Unexpected operation {operation}")


def test_consecutive_batches_share_a_prefix_through_the_previous_glossary(tmp_path):
    book = tmp_path / "book.epub"
    _write_epub(book)
    config = Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {"preset": "fake"},
            "segment": {"max_tokens_per_batch": 70},
            "pipeline": {
                "polish": False,
                "review": False,
                "prescan_concurrency": 1,
            },
            "paths": {"state_dir": str(tmp_path / "state")},
            "output": {"about_page": False},
        }
    )
    model = _Model()
    client = FakeClient(handler=model)
    Orchestrator(config, client).run(str(book))

    calls = [call["messages"] for call in client.calls if call["operation"] == "translation.body"]
    assert len(calls) >= 6
    systems = {messages[0]["content"] for messages in calls}
    users = [messages[1]["content"] for messages in calls]
    rules = prompts.protected_object_rules(["〘object:"])

    # Protected objects change only the batch's own part of the request.
    assert len(systems) == 1
    with_objects = [user for user in users if "〘object:" in user]
    assert with_objects and len(with_objects) < len(users)
    for user in with_objects:
        assert user.index("[Paragraph-specific annotation") < user.index(rules)
        assert user.index(rules) < user.index("[Recent translations]")
    assert not any(rules in user for user in users if "〘object:" not in user)

    # The test only proves something if the glossary grew, a known term came back with its
    # aliases in another order, and the requests span two chapters.
    glossaries = [_section(user, "[Glossary]") for user in users]
    digests = [_section(user, "[Chapter digest]") for user in users]
    assert len(set(glossaries)) >= 3
    assert model.reextracted
    assert len(set(digests)) == 2

    for previous, current in zip(users, users[1:]):
        glossary = _section(previous, "[Glossary]")
        # Before the first term exists, the shared prefix ends with the heading line.
        prefix = previous[: previous.index(glossary) + len(glossary.removesuffix("(none)"))]
        assert current.startswith(prefix)
        if _section(current, "[Glossary]") == glossary and _section(
            current, "[Chapter digest]"
        ) == _section(previous, "[Chapter digest]"):
            digest = _section(previous, "[Chapter digest]")
            assert current.startswith(previous[: previous.index(digest) + len(digest)])
