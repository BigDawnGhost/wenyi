"""A PDF keeps its pages when a bridge reads it, and the bridge reads it only once."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

import pytest
import wenyi_core as wy
from pypdf import PdfReader
from wenyi_core.formats.ingest import pdf_babeldoc
from wenyi_core.formats.pdf_bridge import (
    BabeldocBridgeError,
    BabeldocBridgeUnavailableError,
    BabeldocSessionLostError,
)

from tests.engine_books import BookModel
from tests.engine_bridge import FakeBridge, paragraph, running_bridge
from tests.engine_fixtures import ScriptedModel, focused
from tests.pdf_fixtures import pdf_bytes

BRIDGE = wy.PdfBridge()


@pytest.fixture
def bridge():
    with running_bridge() as service:
        yield service


@pytest.fixture
def pdf(tmp_path) -> Path:
    path = tmp_path / "paper.pdf"
    path.write_bytes(pdf_bytes(["One", "Two"]))
    return path


def locate(payload):
    """The scripted translation only adds a character, so the same words are in it."""
    if "source_with_focus" in payload:
        return {"target_quote": focused(payload), "context": payload["immutable_target"]}
    return {"abstain": True}


def work(project: wy.Project, **options) -> ScriptedModel:
    model = ScriptedModel(locate=locate)
    engine = wy.Engine(model, "en", "zh")
    for batch in project.pending("translate"):
        batch.save(engine.translate(batch, **options))
    return model


def start(pdf: Path, bridge: wy.PdfBridge = BRIDGE) -> wy.Project:
    engine = wy.Engine(ScriptedModel(), "en", "zh")
    return engine.open(pdf.with_suffix(".wenyi"), pdf, pdf=bridge)


def test_units_know_their_page_their_place_in_the_layout_and_their_items(bridge, pdf, tmp_path):
    units = wy.read(pdf, cache=tmp_path / "cache", pdf=BRIDGE)
    assert [(unit.role, unit.meta["page"], str(unit.text)) for unit in units] == [
        ("title", 1, "Ferries"),
        ("body", 1, "Alice read The Lighthouse near the old harbor."),
        ("table_caption", 1, "Table 1. Arrivals."),
        ("body", 2, "We assume  here."),
        ("body", 2, "First item."),
        ("body", 2, "Second item."),
        ("unknown", 2, "12 December"),
    ]
    assert [span.data for span in units[1].text.spans] == [{"kind": "style"}, {"kind": "link"}]
    [formula] = units[3].text.placeholders
    assert (formula.data, formula.hint) == ({"kind": "formula"}, "|g|<1")


def test_translations_return_to_their_paragraphs_lines_and_formulas(bridge, pdf, tmp_path):
    project = start(pdf)
    work(project)
    out = tmp_path / "paper.zh.pdf"
    project.write(out)
    assert len(PdfReader(out).pages) == 2
    assert bridge.sent["translations"] == {
        "0:0": "译Ferries",
        "0:1": "译Alice read The Lighthouse near the old harbor.",
        "0:2": "译Table 1. Arrivals.",
        "1:0": "译We assume  here.",
        "1:1": "译First item.\n译Second item.",
        "1:2": "译12 December",
    }
    placed = {
        name: [(row["id"], row["target_start"], row["target_end"]) for row in value["placements"]]
        for name, value in bridge.sent["annotations"].items()
    }
    assert placed == {
        "0:1": [("style:0", 12, 26), ("link:0", 36, 46)],
        "1:0": [("formula:1", 11, 11)],
        "1:1": [("formula:2", 1, 1), ("formula:3", 14, 14)],
    }
    assert all(
        not value.get("omitted_protected_objects") for value in bridge.sent["annotations"].values()
    )
    assert bridge.sent["rows"] == {
        "1:1": [{"target_start": 0, "target_end": 12}, {"target_start": 13, "target_end": 26}]
    }


def test_formulas_need_no_request_and_styles_can_be_given_up(bridge, pdf, tmp_path):
    project = start(pdf)
    model = work(project, align=False)
    assert {request["operation"] for request in model.requests} == {"translation.body"}
    project.write(tmp_path / "out.pdf")
    annotations = bridge.sent["annotations"]
    assert [row["status"] for row in annotations["0:1"]["placements"]] == ["fallback", "fallback"]
    assert annotations["1:0"]["placements"][0]["status"] == "aligned"


def test_captions_are_translated_but_are_no_context(bridge, pdf):
    project = start(pdf)
    seen = {}
    for batch in project.pending("translate", tokens=1):
        seen[str(batch.units[0].text)] = batch.following()
        batch.save([f"译{unit.text}" for unit in batch])
    assert seen["Alice read The Lighthouse near the old harbor."] == "We assume … here."


def test_the_bridge_reads_a_pdf_once_and_is_not_needed_for_other_formats(pdf, tmp_path):
    with running_bridge() as service:
        start(pdf).close()
        project = start(pdf)
        work(project)
        project.write(tmp_path / "out.pdf")
        project.write(tmp_path / "out-2.pdf", bilingual=True)
        assert service.extracts == [None]
        assert {request["session_id"] for request in service.fillbacks} == {"session-1"}
        project.close()
    project = start(pdf)  # The service has stopped.
    project.write(tmp_path / "out.md")
    assert "译Table 1. Arrivals." in (tmp_path / "out.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("source_first", [False, True])
def test_a_bilingual_pdf_has_both_versions_of_a_page_side_by_side(
    bridge, pdf, tmp_path, source_first
):
    project = start(pdf)
    work(project)
    out = tmp_path / "out.pdf"
    project.write(out, bilingual=True, source_first=source_first)
    pages = PdfReader(out).pages
    assert [float(page.mediabox.width) for page in pages] == [400, 400]
    text = pages[0].extract_text()
    assert (text.index("One") < text.index("Translated 0")) is source_first


def test_pages_limit_the_work_and_belong_to_the_saved_layout(bridge, pdf, tmp_path):
    project = start(pdf, wy.PdfBridge(pages=" 2 "))
    assert {unit.meta["page"] for unit in project.units()} == {2}
    work(project)
    project.write(tmp_path / "out.pdf", bilingual=True)
    [page] = PdfReader(tmp_path / "out.pdf").pages
    assert "Two" in page.extract_text()
    project.close()

    start(pdf, wy.PdfBridge(pages="2")).close()
    assert bridge.extracts == ["2"]
    whole = start(pdf)
    assert bridge.extracts == ["2", None]
    done = [unit.target is not None for unit in whole.units() if unit.meta["page"] == 2]
    assert all(done) and len(whole.pending("translate")) == 1


def test_another_pdf_of_the_same_name_is_read_again(bridge, pdf):
    start(pdf).close()
    pdf.write_bytes(pdf_bytes(["One", "Three"]))
    start(pdf).close()
    assert len(bridge.extracts) == 2


LOST = [
    (404, "session not found"),
    (410, "session cannot be used: BabelDOC version mismatch"),
    (500, "session restore failed: session engine revision mismatch; extract the PDF again"),
]


@pytest.mark.parametrize("answer", LOST)
@pytest.mark.parametrize("bilingual", [False, True])
def test_a_lost_layout_is_read_again_without_losing_translations(
    bridge, pdf, tmp_path, answer, bilingual
):
    project = start(pdf)
    work(project)
    bridge.sessions.clear()
    bridge.lost = answer
    project.write(tmp_path / "out.pdf", bilingual=bilingual)
    assert len(PdfReader(tmp_path / "out.pdf").pages) == 2
    old, new = bridge.fillbacks
    assert (old["session_id"], new["session_id"]) == ("session-1", "session-2")
    assert new["translations"] == old["translations"] and new["rows"] == old["rows"]
    assert new["annotations"] == old["annotations"]
    project.write(tmp_path / "again.pdf")
    assert len(bridge.extracts) == 2


def test_a_layout_that_changed_is_never_filled_by_position(bridge, pdf, tmp_path):
    project = start(pdf)
    work(project)
    out = tmp_path / "out.pdf"
    out.write_bytes(b"the previous edition")
    bridge.sessions.clear()
    bridge.paragraphs[2] = paragraph("0:2", "Table 1. Arrivals and departures.", "table_caption")
    with pytest.raises(BabeldocBridgeError, match="engine.open"):
        project.write(out)
    assert out.read_bytes() == b"the previous edition" and len(bridge.fillbacks) == 1
    project.close()

    project = start(pdf)
    [request] = work(project).bodies
    assert request["items"] == ["Table 1. Arrivals and departures."]
    project.write(out)
    assert bridge.sent["translations"]["0:2"] == "译Table 1. Arrivals and departures."
    assert len(bridge.extracts) == 2


def test_a_bridge_that_forgets_at_once_is_not_asked_forever(bridge, pdf, tmp_path, monkeypatch):
    project = start(pdf)
    monkeypatch.setattr(FakeBridge, "fillback", lambda self, body: (404, b"session not found"))
    with pytest.raises(BabeldocSessionLostError, match="import the PDF again"):
        project.write(tmp_path / "out.pdf")
    assert len(bridge.extracts) == 2


def test_only_a_complete_answer_is_kept(bridge, pdf, tmp_path, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(bridge, "paragraphs", [])
        with pytest.raises(BabeldocBridgeError, match="no paragraphs"):
            start(pdf)
    assert not list((tmp_path / "paper.wenyi.files").rglob("*.json"))
    start(pdf).close()
    [saved] = (tmp_path / "paper.wenyi.files").rglob("*.json")
    saved.write_text(saved.read_text(encoding="utf-8")[:100], encoding="utf-8")
    start(pdf).close()
    assert len(bridge.extracts) == 3
    assert json.loads(saved.read_text(encoding="utf-8"))["extract"]["session_id"] == "session-3"


def test_a_pdf_replaced_while_it_is_read_is_refused(bridge, pdf, monkeypatch):
    extract = pdf_babeldoc._extract

    def replace(*args):
        payload = extract(*args)
        pdf.write_bytes(pdf_bytes(["Other"]))
        return payload

    monkeypatch.setattr(pdf_babeldoc, "_extract", replace)
    with pytest.raises(BabeldocBridgeError, match="changed while"):
        start(pdf)


def test_a_missing_bridge_is_an_error_with_advice(pdf, monkeypatch):
    monkeypatch.setattr("wenyi_core.formats.pdf_bridge.client._sleep", lambda seconds: None)
    with pytest.raises(BabeldocBridgeUnavailableError, match="Start wenyi-babeldoc-bridge"):
        start(pdf, wy.PdfBridge("http://127.0.0.1:9"))


def test_pdf_output_needs_a_pdf_and_a_bridge(pdf, tmp_path):
    text = tmp_path / "story.txt"
    text.write_text("Alice left.", encoding="utf-8")
    for original, bridge in ((text, BRIDGE), (pdf, None)):
        with pytest.raises(ValueError, match="Cannot write .pdf.*PdfBridge"):
            wy.write(
                [], tmp_path / "out.pdf", original=original, target="zh", cache="c", pdf=bridge
            )
    units = wy.read(text, pdf=BRIDGE)  # A program for several formats may always pass it.
    wy.write(units, tmp_path / "out.txt", original=text, target="zh", pdf=BRIDGE)


@pytest.mark.parametrize(
    "arguments",
    [
        {"url": "127.0.0.1:8765"},
        {"pages": ""},
        {"pages": "first"},
        {"pages": "1-2-3"},
        {"pages": "1,,2"},
        {"timeout": 0},
    ],
)
def test_unusable_settings_are_reported_at_once(arguments):
    with pytest.raises(ValueError):
        wy.PdfBridge(**arguments)


def test_the_built_in_workflow_uses_a_bridge_too(bridge, pdf, tmp_path):
    seen = []

    def select(unit):
        seen.append((unit.role, unit.meta["page"]))
        return unit.role != "table_caption"

    flow = wy.BookWorkflow(
        wy.Engine(BookModel(), "en", "zh"),
        folder=tmp_path / "work",
        select=select,
        review=False,
        pdf_backend="babeldoc",
    )
    out = tmp_path / "paper.zh.pdf"
    assert flow.run(pdf, out).files == (out,)
    assert ("table_caption", 1) in seen
    assert bridge.sent["translations"]["0:2"] == "Table 1. Arrivals."
    assert bridge.sent["translations"]["0:0"] == "译Ferries"
    [both] = flow.export(pdf, out, bilingual=True).files
    assert PdfReader(BytesIO(both.read_bytes())).pages[0].mediabox.width == 400
    assert len(bridge.extracts) == 1
