"""Use one house language pack for text tasks and independent export settings, offline."""

from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from wenyi_core.config import Config
from wenyi_core.i18n.prompts import render
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.document import Chapter, Document, Segment
from wenyi_core.sdk.editions import render_book
from wenyi_core.sdk.languages import (
    DirectionPolicy,
    ExportLanguage,
    LanguagePack,
    LanguagePolicy,
    LanguageVariant,
    PolicyContext,
)
from wenyi_core.sdk.steps import Passage
from wenyi_core.sdk.steps.models import translate_step


def main() -> None:
    australian = LanguageVariant("en-AU", base="en", label="Australian English", inherit_rules=True)
    editorial = LanguagePack(
        "Harbour Press",
        variants=(australian,),
        directions={
            ("ja", "en-AU"): DirectionPolicy(
                defaults=LanguagePolicy(target_guidance="Use Australian spelling."),
                phases={"translation": LanguagePolicy(style="Keep the narrator understated.")},
                tasks={"title_translator": LanguagePolicy(title_rule="Use sentence case.")},
            ),
        },
    )
    title = editorial.resolve(PolicyContext("ja", "en-AU", task_groups=("title_translator",)))
    assert "Use sentence case." in render(
        "title_translator_system", src="ja", tgt="en-AU", plan=title
    )

    # Config still selects a packaged execution base; the explicit variant sets the prompt label.
    config = Config(source_lang="ja", target_lang="en")
    prepared = translate_step(
        config,
        client=FakeClient(handler=lambda *_: '{"translations":["The harbour was still."]}'),
        language_pack=editorial,
        target="en-AU",
        policy=LanguagePolicy(punctuation="Use single quotes for direct speech."),
    ).prepare((Passage("1", "港は静かだった。"),))
    assert "Australian English" in prepared.messages[0]["content"]
    assert "Use single quotes" in prepared.messages[0]["content"]
    (passage,) = prepared.run()

    # Publishing metadata is a separate choice and does not rerun translation.
    publication = LanguagePack(
        "Harbour Press edition",
        directions={
            ("ja", "en"): DirectionPolicy(
                export=ExportLanguage(language_tag="en-AU", docx_target_font="Book Antiqua"),
            ),
        },
    )
    book = Document(
        title="The Harbour",
        source_lang="ja",
        target_lang="en",
        fmt="txt",
        chapters=[
            Chapter(
                index=0, segments=[Segment(index=0, source=passage.source, target=passage.target)]
            )
        ],
    )
    with TemporaryDirectory() as directory:
        destination = Path(directory) / "harbour.html"
        render_book(book, destination, format="html", language_pack=publication)
        assert '<html lang="en-AU">' in destination.read_text(encoding="utf-8")

        destination = destination.with_suffix(".docx")
        render_book(book, destination, format="docx", language_pack=publication)
        with ZipFile(destination) as archive:
            assert b'w:ascii="Book Antiqua"' in archive.read("word/document.xml")


if __name__ == "__main__":
    main()
