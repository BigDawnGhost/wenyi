"""Run with: uv run python examples/sdk/write_editions.py OUTPUT_DIRECTORY."""

import argparse
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from bs4 import BeautifulSoup
from wenyi_core.config import Config
from wenyi_core.ingest.html_reader import read_html
from wenyi_core.sdk.documents import ReadRequest, ReadResult, parse_book
from wenyi_core.sdk.editions import (
    BackfillSnapshot,
    EditionSnapshot,
    NativeBackfillMapping,
    backfill_book,
    check_backfill,
    render_book,
)


# region custom_writer
def write_json(edition: EditionSnapshot, output: Path) -> None:
    rows = [{"id": p.id, "source": p.source, "target": p.target} for p in edition.passages]
    output.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


# endregion custom_writer


# region native_reader_custom_backfill
def fill_single_paragraph(snapshot: BackfillSnapshot, output: Path) -> None:
    # This callback is intentionally limited to the example's one-paragraph template.
    assert isinstance(snapshot.mapping, NativeBackfillMapping)
    [slot] = snapshot.mapping.slots
    [passage] = snapshot.edition.passages
    assert slot.passage_id == passage.id and slot.anchor and not slot.continuation
    page = BeautifulSoup(snapshot.template, "html.parser")
    [paragraph] = page.find_all("p")
    paragraph.string = passage.source if passage.target is None else passage.target
    output.write_text(str(page), encoding="utf-8")


# endregion native_reader_custom_backfill


# region custom_reader_native_backfill
def read_whole_html(request: ReadRequest) -> ReadResult:
    # Customize chapter grouping but retain the native parser's template and anchors.
    document = read_html(
        str(request.source_path), request.source_lang, request.target_lang, chapter_tags=None
    )
    return ReadResult(document, mapping_format="wenyi:html@1")


# endregion custom_reader_native_backfill


def run(output_dir: Path) -> None:
    with TemporaryDirectory() as directory:
        source = Path(directory) / "tides.html"
        source.write_text(
            '<!doctype html><html lang="en"><head><title>Tides</title></head>'
            '<body><article id="tides"><p>The tide turned.</p></article></body></html>',
            encoding="utf-8",
        )

        # region editions
        book = parse_book(source, Config(source_lang="en", target_lang="zh"))
        native = output_dir / "tides.native.html"
        check_backfill(book, native)  # Before calling any paid text step.

        # Bring an existing draft; no model or service is called in this example.
        [passage] = book.passages()
        translated = book.with_passages((replace(passage, target="潮水转向了。"),))

        backfill_book(translated, native)  # Retains the original article wrapper.
        render_book(translated, output_dir / "tides.epub")  # New, reflowed EPUB.
        render_book(translated, output_dir / "tides.json", writer=write_json)
        # endregion editions

        # region replace_either_adapter
        backfill_book(
            translated,
            output_dir / "tides.custom.html",
            backfiller=fill_single_paragraph,
            mapping_format="wenyi:html@1",
        )
        custom = parse_book(
            source, Config(source_lang="en", target_lang="zh"), reader=read_whole_html
        )
        [passage] = custom.passages()
        backfill_book(
            custom.with_passages((replace(passage, target="潮水转向了。"),)),
            output_dir / "tides.custom-read.html",
        )
        # endregion replace_either_adapter


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path)
    run(parser.parse_args().output_directory)
