"""The built-in workflow in one call, and every choice a caller can make about it."""

from __future__ import annotations

import importlib
import json
import re
import shutil
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
import wenyi_core as wy
from wenyi_core import Draft

from tests.engine_books import BookModel, member, write_book
from tests.engine_fixtures import ScriptedModel


@pytest.fixture
def book(tmp_path) -> Path:
    return write_book(tmp_path / "book.epub")


def workflow(model, tmp_path, *, prompts=None, readings="hint", **choices) -> wy.BookWorkflow:
    choices.setdefault("review", False)
    engine = wy.Engine(model, "en", "zh", prompts=prompts, readings=readings)
    return wy.BookWorkflow(engine, folder=tmp_path / "work", **choices)


def test_one_call_produces_a_book_and_continues_when_repeated(book, tmp_path):
    model = BookModel()
    out = tmp_path / "out.epub"
    result = workflow(model, tmp_path, review=True).run(book, out)
    assert result.files == (out,) and result.issues == ()
    assert "<h1>译One</h1>" in member(out, "1.xhtml")
    assert "译Part Two: Return" in member(out, "nav.xhtml")
    again = BookModel()
    workflow(again, tmp_path, review=True).run(book, out)
    assert again.calls == []
    [bilingual] = workflow(again, tmp_path).export(book, out, bilingual=True).files
    assert bilingual.name == "out-bi.epub" and "Second." in member(bilingual, "2.xhtml")


def test_a_copy_of_the_workflow_is_a_workflow_of_your_own(book, tmp_path, monkeypatch):
    """The built-in workflow has no privileges: it runs from anywhere under any name."""
    source = Path(importlib.import_module("wenyi_core.pipeline").__path__[0])
    shutil.copytree(source, tmp_path / "my_workflow", ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.syspath_prepend(tmp_path)
    mine = importlib.import_module("my_workflow.workflow").BookWorkflow
    assert mine is not wy.BookWorkflow and mine.__module__ == "my_workflow.workflow"
    outputs, requests = [], []
    for flow in (mine, wy.BookWorkflow):
        model, out = BookModel(), tmp_path / f"{flow.__module__}.epub"
        engine = wy.Engine(model, "en", "zh")
        flow(engine, folder=tmp_path / flow.__module__, review=True).run(book, out)
        outputs.append({name: member(out, name) for name in ("1.xhtml", "2.xhtml", "nav.xhtml")})
        requests.append(sorted(json.dumps(call["messages"]) for call in model.calls))
    assert outputs[0] == outputs[1] and "译One" in outputs[0]["1.xhtml"]
    assert requests[0] == requests[1]


def test_stages_can_be_run_one_at_a_time(book, tmp_path):
    model = BookModel(issues=[{"index": 0, "type": "missing", "detail": "d", "suggestion": "s"}])
    flow = workflow(
        model, tmp_path, review_agent_loop=False, review_fix_loop=False, review_autofix=False
    )
    flow.translate(book)
    assert "review.scan" not in {call["operation"] for call in model.calls}
    assert flow.review(book).issues[0]["detail"] == "d"
    out = tmp_path / "out.txt"
    assert flow.export(book, out).files == (out,)


def test_unselected_chapters_stay_out_of_every_stage(book, tmp_path):
    model = BookModel()
    out = tmp_path / "out.epub"
    workflow(
        model,
        tmp_path,
        review=True,
        select=lambda unit: unit.meta["chapter_title"] != "Part Two: Return",
    ).run(book, out)
    # The note's text still explains the sentence that refers to it.
    shown = model.sent().replace("A note.", "")
    assert "Second." not in shown and "Part Two" not in shown
    assert "<p>Second.</p>" in member(out, "2.xhtml") and "<h1>Two</h1>" in member(out, "2.xhtml")
    assert "译One" in member(out, "nav.xhtml") and "译Part" not in member(out, "nav.xhtml")


def test_notes_can_be_left_untranslated_and_unread(book, tmp_path):
    model = BookModel()
    out = tmp_path / "out.epub"
    workflow(model, tmp_path, select=lambda unit: unit.role != "note", note_context=False).run(
        book, out
    )
    assert "A note." not in model.sent()
    page = member(out, "2.xhtml")
    assert "<p>译Second.</p>" in page and "<p>A note.</p>" in page
    # The link to the note is still placed, and formulas still travel with the text.
    assert 'href="2.xhtml#n1"' in member(out, "1.xhtml") and "<math" in member(out, "1.xhtml")


def test_the_choice_can_change_while_work_is_kept(book, tmp_path):
    out = tmp_path / "out.epub"
    workflow(BookModel(), tmp_path, select=lambda unit: unit.role != "note").run(book, out)
    model = BookModel()
    workflow(model, tmp_path, select=lambda unit: True).run(book, out)
    bodies = [request["items"] for request in model.scripted.bodies]
    assert bodies == [["A note."]]
    assert "<p>译A note.</p>" in member(out, "2.xhtml")
    # Without a choice, the last one stays in force; finished text is never taken back.
    silent = BookModel()
    workflow(silent, tmp_path).run(book, out)
    workflow(silent, tmp_path, select=lambda unit: False).run(book, out)
    assert silent.calls == []
    assert "<p>译A note.</p>" in member(out, "2.xhtml")


def test_prompts_are_set_per_step_and_identify_saved_work(book, tmp_path):
    model = BookModel()
    flow = workflow(
        model,
        tmp_path,
        review=True,
        prompts={
            "translate": wy.Prompt(system="You translate logbooks for $5.", instructions="Terse."),
            "polish": "No adverbs.",
            "review": "Only report numbers.",
            "summarize": "Focus on the sea.",
            "describe_style": "Mention the weather.",
        },
    )
    flow.run(book, tmp_path / "out.epub")
    body = model.sent("translation.body")
    assert "You translate logbooks for $5." in body and "Terse." in body
    assert "experienced literary translator" not in body
    assert "Terse." in model.sent("translation.title")
    assert "No adverbs." in model.sent("polish.body")
    assert "Only report numbers." in model.sent("review.scan")
    assert "Focus on the sea." in model.sent("synopsis.chapter")
    assert "Focus on the sea." not in model.sent("analysis.style")
    assert "Mention the weather." in model.sent("analysis.style")

    # A new review prompt asks for a new review, but nothing is translated again.
    second = BookModel()
    workflow(second, tmp_path, review=True, prompts={"review": "Report everything."}).review(book)
    assert {call["operation"] for call in second.calls} == {"review.scan"}


def test_choices_that_cannot_work_are_reported_at_once(tmp_path):
    with pytest.raises(ValueError, match="does not use the prompt 'polish'"):
        workflow(BookModel(), tmp_path, prompts={"polish": "x"}, polish=False)
    with pytest.raises(TypeError, match="PrecisionTranslator accepts instructions"):
        prompts = {"translate": wy.Prompt(system="x")}
        workflow(BookModel(), tmp_path, prompts=prompts, translation_mode="three_draft_synthesis")
    with pytest.raises(ValueError, match="Unknown readings: 'loud'"):
        workflow(BookModel(), tmp_path, readings="loud")
    with pytest.raises(ValueError, match="polsih"):
        workflow(BookModel(), tmp_path, polsih=False)
    with pytest.raises(TypeError, match="named models"):
        workflow(ScriptedModel(), tmp_path)
    with pytest.raises(ValueError, match="Cannot write .xyz"):
        workflow(BookModel(), tmp_path).export("a.txt", "b.xyz")
    assert not (tmp_path / "work").exists()


def test_a_step_can_be_replaced(book, tmp_path):
    class Machine(wy.Translator):
        def draft(self, texts, **context):
            return Draft(tuple(f"机{text}" for text in texts))

    model = BookModel()
    out = tmp_path / "out.txt"
    workflow(model, tmp_path, steps={wy.Translator: Machine}, polish=False).run(book, out)
    assert model.sent("translation.body") == ""
    assert "机Second." in out.read_text(encoding="utf-8")


def test_own_function_runs_the_whole_workflow(book, tmp_path):
    scripted = BookModel()

    def generate(messages, name):
        text = messages[0]["content"] + messages[-1]["content"]
        operation = next(
            name
            for hint, name in (
                ("title translator", "translation.title"),
                ("chapter digest writer", "synopsis.chapter"),
                ("synopsis writer", "synopsis.book"),
                ("pre-translation analyst", "analysis.style"),
                ("extractor", "glossary.extract"),
                ("INPUT JSON", "annotation.align"),
                ("paragraphs to translate", "translation.body"),
            )
            if hint in text
        )
        return scripted.scripted.complete(messages, operation=operation)

    out = tmp_path / "out.txt"
    workflow(wy.Model("company/v1", call=generate), tmp_path, polish=False).run(book, out)
    assert "译Second." in out.read_text(encoding="utf-8")


# Pronunciation printed above words.

RUBY = "<p>彼は<ruby>強敵<rt>とも</rt></ruby>と<ruby>東京<rt>とうきょう</rt></ruby>へ行く。</p>"


@pytest.mark.parametrize(
    "readings, shown",
    [
        ("hint", "彼は強敵〘とも〙と東京〘とうきょう〙へ行く。"),
        ("ignore", "彼は強敵と東京へ行く。"),
        ("inline", "彼は強敵（とも）と東京（とうきょう）へ行く。"),
        (
            wy.Readings(
                lambda text: f"[{text}]" if text == "とも" else "", "Keep bracketed glosses."
            ),
            "彼は強敵[とも]と東京へ行く。",
        ),
    ],
)
def test_readings_change_what_the_model_sees_but_not_the_book(tmp_path, readings, shown):
    book = write_book(tmp_path / "book.epub", {"1.xhtml": f"<h1>一</h1>{RUBY}"})
    model = BookModel()
    out = tmp_path / "out.epub"
    engine = wy.Engine(model, "ja", "zh", readings=readings)
    wy.BookWorkflow(engine, folder=tmp_path / "work", review=True).run(book, out, bilingual=True)
    assert shown in [item for request in model.scripted.bodies for item in request["items"]]
    assert shown in model.sent("review.scan")
    [written] = tmp_path.glob("out*.epub")
    assert "<rt>とも</rt>" in member(written, "1.xhtml")  # The original edition is untouched.
    if isinstance(readings, wy.Readings):
        assert "Keep bracketed glosses." in model.sent("translation.body")


def test_readings_keep_objects_in_place(tmp_path):
    text = wy.RichTextBuilder().text("強敵〘とも〙が").placeholder("{x}").text("を見た〘みた〙。")
    text = replace(text.build(), readings=True)
    model = ScriptedModel()
    [out] = wy.Translator(model, "ja", "zh", readings="inline").translate([text])
    assert re.fullmatch(
        r"強敵（とも）が〘object:[^〙]+〙を見た（みた）。", model.bodies[0]["items"][0]
    )
    assert str(out) == "译強敵（とも）が{x}を見た（みた）。"
    with pytest.raises(TypeError, match="readings"):
        wy.Polisher(model, "ja", "zh", readings="ignore")


def test_precision_translation_honours_readings(tmp_path):
    book = write_book(tmp_path / "book.epub", {"1.xhtml": f"<h1>一</h1>{RUBY}"})
    seen = []

    def reply(messages):
        packet = json.loads(re.search(r"\{.*\}", messages[1]["content"], re.S)[0])  # type: ignore[index]
        seen.extend(packet["sources"])
        return {"translations": [f"译{source}" for source in packet["sources"]]}

    model = BookModel()
    model.scripted._answers |= {"translation.body": reply, "polish.body": reply}
    out = tmp_path / "out.txt"
    engine = wy.Engine(model, "ja", "zh", readings="ignore", prompts={"translate": "Be exact."})
    wy.BookWorkflow(
        engine,
        folder=tmp_path / "work",
        review=False,
        translation_mode="three_draft_synthesis",
    ).run(book, out)
    assert "彼は強敵と東京へ行く。" in seen
    assert "Be exact." in model.sent("translation.body") and "Be exact." in model.sent(
        "polish.body"
    )
    assert "译彼は強敵と東京へ行く。" in out.read_text(encoding="utf-8")


def test_written_book_is_a_valid_archive(book, tmp_path):
    out = tmp_path / "out.epub"
    workflow(BookModel(), tmp_path).run(book, out)
    with zipfile.ZipFile(out) as archive:
        assert archive.testzip() is None
