"""BookExport writes saved book state; the workflow and the applications export through it."""

from __future__ import annotations

import pytest
import wenyi_core as wy
from wenyi_core.formats.assemble.policy import export_plan
from wenyi_core.formats.assemble.writer_common import default_output_format
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.document import MINERU_EPUB_DIGEST
from wenyi_core.pipeline.orchestrator import Orchestrator
from wenyi_core.storage.file import FileStorage

from tests.fake_llm import routing_handler
from tests.pipeline_fixtures import fake_pipeline_config
from tests.sample_data import write_sample_txt


@pytest.fixture()
def book(tmp_path):
    source = tmp_path / "novel.txt"
    write_sample_txt(str(source))
    store = FileStorage(str(tmp_path / "state" / "novel"))
    workflow = Orchestrator(
        fake_pipeline_config(str(tmp_path / "state")),
        client=FakeClient(handler=routing_handler),
        storage=store,
    )
    workflow.run_steps(str(source), {"translate"})
    return store, source


def test_an_export_decides_everything_before_it_writes(book, tmp_path):
    store, source = book
    kept = store.list_artifacts("language-policies/")

    edition = wy.BookExport(store, source, bilingual=True, source_first=True)

    assert edition.format == "epub"
    assert edition.policy.context.order == "source_first"
    # The plan identifies the whole saved state, not only the source file.
    expected = export_plan(store, "epub", bilingual=True, order="source_first")
    assert edition.policy.fingerprint == expected.fingerprint
    assert store.list_artifacts("language-policies/") == kept
    assert not (tmp_path / "output").exists()

    destination = tmp_path / "out" / "novel.zh-bi.epub"
    assert edition.write(destination) == str(destination)
    assert destination.is_file()


def test_without_a_destination_the_edition_goes_beside_the_original(book, tmp_path):
    store, source = book

    path = wy.BookExport(store, source, format="txt").write()

    assert path == str(tmp_path / "output" / "novel.zh.txt")


def test_impossible_choices_fail_before_any_file_exists(book, tmp_path):
    store, source = book
    original = source.read_bytes()

    with pytest.raises(ValueError, match="Unsupported output format: odt"):
        wy.BookExport(store, source, format="odt")
    with pytest.raises(ValueError, match="only available for BabelDOC"):
        wy.BookExport(store, source, format="pdf")
    edition = wy.BookExport(store, source, format="txt")
    with pytest.raises(ValueError, match="must not point at the source"):
        edition.check(source)
    with pytest.raises(ValueError, match="must not point at the source"):
        edition.write(source)

    assert source.read_bytes() == original
    assert not (tmp_path / "output").exists()


def test_a_standalone_export_keeps_the_plan_it_writes_with(book, tmp_path):
    store, source = book
    config = fake_pipeline_config(str(tmp_path / "state"))
    workflow = Orchestrator(config, client=FakeClient(handler=routing_handler), storage=store)

    workflow.run_assemble(str(source), out_format="txt", out_path=str(tmp_path / "novel.zh.txt"))

    edition = wy.BookExport(store, source, format="txt", about_page=config.output.about_page)
    key = f"language-policies/{edition.policy.fingerprint}.json"
    assert key in store.list_artifacts("language-policies/")


@pytest.mark.parametrize(
    ("fmt", "meta", "expected"),
    [
        ("epub", {}, "epub"),
        ("text", {}, "epub"),
        ("html", {}, "html"),
        ("docx", {}, "docx"),
        ("pdf", {MINERU_EPUB_DIGEST: "0" * 64}, "epub"),
        ("pdf", {"pdf_export": "babeldoc"}, "pdf"),
    ],
)
def test_the_saved_state_decides_the_default_format(fmt, meta, expected):
    assert default_output_format({"fmt": fmt, "meta": meta}) == expected
