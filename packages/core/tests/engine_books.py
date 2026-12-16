"""A small EPUB with a footnote, a formula, links and an image, and a model that can place them."""

from __future__ import annotations

import json
import re
import zipfile
from collections.abc import Callable, Mapping
from pathlib import Path

from wenyi_core.llm.providers.fake import FakeClient

from tests.engine_fixtures import ScriptedModel, focused, numbered, polish_reply

MATH = '<math xmlns="http://www.w3.org/1998/Math/MathML"><mi>x</mi></math>'
PAGES = {
    "1.xhtml": (
        "<h1>One</h1>"
        '<p>She saw <a href="2.xhtml#n1" epub:type="noteref">1</a> it.</p>'
        f'<p>Let {MATH} be <a href="2.xhtml">the second page</a> positive.</p>'
        '<p><a href="2.xhtml"><img src="i.png" alt="pic"/> whole link</a></p>'
    ),
    "2.xhtml": (
        '<h1>Two</h1><p>Second.</p><aside epub:type="footnote" id="n1"><p>A note.</p></aside>'
    ),
}


CONTENTS = {"1.xhtml": "One", "2.xhtml": "Part Two: Return"}


def write_book(
    path: Path, content: Mapping[str, str] = PAGES, contents: Mapping[str, str] = CONTENTS
) -> Path:
    """Write an EPUB with the given pages, a contents page and one image."""
    links = "".join(f'<li><a href="{name}">{title}</a></li>' for name, title in contents.items())
    pages = "".join(
        f'<item id="p{i}" href="{name}" media-type="application/xhtml+xml"/>'
        for i, name in enumerate(content)
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr(
            "META-INF/container.xml",
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
            '<rootfiles><rootfile full-path="c.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        archive.writestr(
            "c.opf",
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="u">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="u">x'
            "</dc:identifier><dc:title>The Lighthouse</dc:title><dc:language>en</dc:language>"
            f"<dc:subject>Sea stories</dc:subject></metadata><manifest>{pages}"
            '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
            '<item id="i" href="i.png" media-type="image/png"/></manifest>'
            "<spine>"
            + "".join(f'<itemref idref="p{i}"/>' for i in range(len(content)))
            + "</spine></package>",
        )
        for name, body in {
            **content,
            "nav.xhtml": f'<nav epub:type="toc"><ol>{links}</ol></nav>',
        }.items():
            archive.writestr(
                name,
                '<html xmlns="http://www.w3.org/1999/xhtml" '
                f'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>t</title></head>'
                f"<body>{body}</body></html>",
            )
        archive.writestr("i.png", b"\x89PNG\r\n\x1a\n" + bytes(20))
    return path


def member(path: Path, name: str) -> str:
    with zipfile.ZipFile(path) as archive:
        return archive.read(name).decode("utf-8")


def locate(payload: dict) -> dict:
    """Answer exactly for ScriptedModel's translation, which only prepends one character."""
    target = payload["immutable_target"]
    if "source_with_focus" in payload:
        return {"target_quote": focused(payload), "context": target}
    [marker] = payload["markers"]
    position = payload["source_with_markers"].index(marker) + 1
    replacement = target[:position] + marker + target[position:]
    return {"id": payload["id"], "search": target, "replacement": replacement}


class BookModel(FakeClient):
    """Answer every operation of the built-in workflow and keep the translation requests."""

    def __init__(self, *, issues=(), translate: Callable[[str], str] = lambda text: f"译{text}"):
        self.scripted = ScriptedModel(
            translate,
            locate=locate,
            answers={
                "translation.title": lambda m: {
                    "titles": [
                        f"译{t}" for t in numbered(m[-1]["content"], "[Titles to translate]")
                    ]
                },
                "synopsis.chapter": lambda m: "Digest.",
                "synopsis.book": lambda m: "Synopsis.",
                "analysis.style": lambda m: {"tone": "calm"},
                "glossary.extract": lambda m: {"terms": []},
                "polish.body": self.polish,
                "review.scan": lambda m: {
                    "issues": list(issues),
                    "reviewed_segments": len(
                        re.findall(r"^\[\d+\] Source", m[-1]["content"], re.M)
                    ),
                    "complete": True,
                },
            },
        )
        super().__init__(
            lambda messages, operation, json_mode: self.scripted.complete(
                messages, operation=operation
            )
        )

    @staticmethod
    def polish(messages):
        previous = messages[-2]["content"] if len(messages) > 2 else ""
        if previous:
            return {"polished": json.loads(previous)["translations"]}
        return polish_reply(lambda text: text)(messages)

    def sent(self, operation: str = "") -> str:
        """Everything the model was shown, optionally for one operation."""
        return "\n".join(
            json.dumps(call["messages"], ensure_ascii=False)
            for call in self.calls
            if operation in ("", call["operation"])
        )
