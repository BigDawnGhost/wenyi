"""The built-in workflow in one call, and every choice a caller can make about it."""

from __future__ import annotations

import importlib
import json
import re
import shutil
import threading
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
import wenyi_core as wy
from wenyi_core import Draft

from tests.engine_books import MATH, PAGES, BookModel, member, write_book
from tests.engine_fixtures import ScriptedModel, fix_reply


@pytest.fixture
def book(tmp_path) -> Path:
    return write_book(tmp_path / "book.epub")


def precise_reply(messages):
    packet = json.loads(re.search(r"\{.*\}", messages[1]["content"], re.S)[0])  # type: ignore[index]
    return {"translations": [f"译{source}" for source in packet["sources"]]}


class DisputedBookModel(BookModel):
    """Find the same fault in every block, and settle on another wording in each chapter."""

    def __init__(self, subject: str = "One") -> None:
        issue = {"index": 0, "type": "terminology", "detail": "d", "suggestion": "s"}
        super().__init__(issues=[issue])
        self.subject = subject
        self.scripted._answers |= {
            "glossary.extract": lambda m: {
                "terms": [
                    {"source": subject, "target": "译", "type": "person", "scope": "stable"},
                ]
            },
            "glossary.note": lambda m: {"updates": []},
            "review.verify": self.verify,
            "autofix.verify": self.verify,
            "review.arbitrate": self.arbitrate,
            "review.fix": fix_reply(self.fix),
            "autofix.fix": fix_reply(self.fix),
        }

    @staticmethod
    def fix(user: str) -> str:
        return user.split(" translation]\n", 1)[1].split("\n\nMake only", 1)[0] + "！"

    def look_up(self, messages):
        """Ask for passages before deciding, as a careful model does."""
        if len(messages) > 2:
            return None
        requests = [
            ("term_occurrences", {"term": self.subject, "context_radius": 1}),
            ("segment_context", {"chapter": 0, "index": 0}),
        ]
        return {
            "action": "request_evidence",
            "requests": [
                {"request_id": tool, "tool": tool, "arguments": arguments}
                for tool, arguments in requests
            ],
            "complete": False,
        }

    def verify(self, messages):
        user = messages[1]["content"]
        chapter = re.findall(r"^Chapter: (\d+)", user, re.M)[0]
        wording = {"kind": "term", "subject_source": self.subject, "proposed_value": f"第{chapter}"}
        decision = {"verdict": "confirmed", "detail": "d", "suggestion": "s", "evidence_refs": []}
        return self.look_up(messages) or {
            "action": "final",
            "decisions": [
                {"candidate_id": identity, "consistency": wording, **decision}
                for identity in dict.fromkeys(re.findall(r'"candidate_id": "([^"]+)"', user))
            ],
            "new_issues": [],
            "complete": True,
        }

    def arbitrate(self, messages):
        conflict = re.findall(r'"conflict_id": "([^"]+)"', messages[1]["content"])[0]
        return self.look_up(messages) or {
            "action": "final",
            "conflict_id": conflict,
            "status": "suggested",
            "recommended_value": "第0",
            "reason": "r",
            "evidence_refs": [],
            "complete": True,
        }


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


def test_chapters_are_summarized_from_what_the_engine_summarizes(book, tmp_path):
    model = BookModel()
    workflow(model, tmp_path).run(book, tmp_path / "out.epub")
    sources = [
        call["messages"][-1]["content"].split("\n\n")[0].split("\n", 1)[1]
        for call in model.calls
        if call["operation"] == "synopsis.chapter"
    ]
    assert sorted(sources) == sorted(wy.chapter_texts(wy.read(book)).values())
    assert "A note." not in model.sent("synopsis.chapter")
    assert "mappings" not in model.sent("synopsis.book")


def test_the_choice_can_change_while_work_is_kept(book, tmp_path):
    out = tmp_path / "out.epub"
    workflow(BookModel(), tmp_path, select=lambda unit: unit.role != "note").run(book, out)
    model = BookModel()
    workflow(model, tmp_path, select=lambda unit: True).run(book, out)
    bodies = [request["items"] for request in model.scripted.bodies]
    assert bodies == [["A note."]]
    assert "<p>译A note.</p>" in member(out, "2.xhtml")
    # Without a choice, the last one stays in force. What is rejected later is written in its
    # source text, and nothing is asked for that.
    silent = BookModel()
    workflow(silent, tmp_path).run(book, out)
    workflow(silent, tmp_path, select=lambda unit: False).run(book, out)
    assert silent.calls == []
    assert "<p>A note.</p>" in member(out, "2.xhtml")


FILLER = "The keeper counted the waves that broke against the old stone wall tonight. "


def long_book(path: Path, ending: str, *, sentences: int = 95) -> Path:
    """A book whose first paragraph is too long for one piece: the workflow keeps it as two."""
    paragraph = FILLER * sentences + ending
    pages = {
        "1.xhtml": f"<h1>One</h1><p>{paragraph}</p><p>After it.</p>",
        "2.xhtml": PAGES["2.xhtml"],
    }
    return write_book(path, pages)


def test_select_sees_a_long_paragraph_whole(tmp_path):
    book = long_book(
        tmp_path / "book.epub",
        'Then he opened <a href="2.xhtml">the map</a> and found the SECRET'
        '<a href="2.xhtml#n1" epub:type="noteref">1</a>.',
    )
    seen = []

    def wanted(unit):
        seen.append(unit)
        return "SECRET" not in str(unit.text)

    model = BookModel()
    out = tmp_path / "out.epub"
    workflow(model, tmp_path, select=wanted).run(book, out)
    # Every time it is asked, select sees the units read returns: the link, the note and the
    # end of the paragraph are where they are in the book.
    units = [unit for unit in wy.read(book) if unit.group != "titles"]
    assert seen == units * (len(seen) // len(units))
    assert "SECRET" not in model.sent()
    page = member(out, "1.xhtml")
    assert "found the SECRET" in page and "译The keeper" not in page
    assert "<p>译After it.</p>" in page


def test_a_rejected_translation_is_written_in_the_source_and_kept(book, tmp_path):
    out = tmp_path / "out.epub"
    workflow(BookModel(), tmp_path).run(book, out)
    silent = BookModel()
    no_notes = workflow(silent, tmp_path, select=lambda unit: unit.role != "note")
    no_notes.export(book, out)
    [bilingual] = no_notes.export(book, out, bilingual=True).files
    assert silent.calls == []
    page = member(out, "2.xhtml")
    assert "<p>A note.</p>" in page and "译A note." not in page and "<p>译Second.</p>" in page
    assert "译A note." not in member(bilingual, "2.xhtml")
    # An export does not change the saved choice; a run does, and without a new choice it stays.
    workflow(silent, tmp_path).export(book, out)
    assert "<p>译A note.</p>" in member(out, "2.xhtml")
    no_notes.run(book, out)
    workflow(silent, tmp_path).export(book, out)
    assert "<p>A note.</p>" in member(out, "2.xhtml")
    workflow(silent, tmp_path, select=lambda unit: True).run(book, out)
    assert "<p>译A note.</p>" in member(out, "2.xhtml")
    assert silent.scripted.bodies == []


def test_a_long_paragraph_is_left_out_or_continued_whole(tmp_path):
    book = long_book(tmp_path / "book.epub", "The SECRET is the last sentence.", sentences=150)
    interrupted = BookModel()
    interrupted.scripted.fail_on = "SECRET"
    with pytest.raises(ConnectionError):
        workflow(interrupted, tmp_path).translate(book)
    out = tmp_path / "out.epub"
    rejected = workflow(BookModel(), tmp_path, select=lambda u: "SECRET" not in str(u.text))
    rejected.export(book, out)
    page = member(out, "1.xhtml")
    assert "译The keeper" not in page and "The SECRET is the last sentence." in page
    model = BookModel()
    workflow(model, tmp_path).run(book, out)
    # The part that was translated is not asked for again; the rest is.
    items = [item for request in model.scripted.bodies for item in request["items"]]
    assert not any(item.startswith("The keeper") for item in items)
    assert any("The SECRET is the last sentence." in item for item in items)
    page = member(out, "1.xhtml")
    assert "译The keeper" in page and "The SECRET is the last sentence." in page


def test_the_parts_of_a_long_paragraph_keep_the_space_between_them(tmp_path):
    sentence = "守灯人在夜里数着拍打旧石墙的浪花。"
    book = write_book(
        tmp_path / "book.epub", {"1.xhtml": f"<h1>一</h1><p>{sentence * 70}</p>"}, {"1.xhtml": "一"}
    )

    def english(text: str) -> str:  # A model answers without the white space at the edges.
        return " ".join(["He counted the waves."] * text.count("。")) or "One"

    model = BookModel(translate=english)
    out = tmp_path / "out.epub"
    wy.BookWorkflow(wy.Engine(model, "zh", "en"), folder=tmp_path / "work", review=False).run(
        book, out
    )
    assert len(model.scripted.bodies) == 2
    page = member(out, "1.xhtml")
    assert page.count("He counted the waves.") == 70 and "waves.He" not in page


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


# What the workflow calls on each step. A new step belongs here too.
WORKFLOW_METHODS = {
    wy.Aligner: ("align_unit",),
    wy.Analyst: ("analyze", "digest_chapter", "book_synopsis"),
    wy.EvidenceReviewer: ("review_chunk", "arbitrate"),
    wy.Polisher: ("refine",),
    wy.PrecisionTranslator: ("draft", "synthesize"),
    wy.Reviewer: ("scan",),
    wy.Reviser: ("propose",),
    wy.TermExtractor: ("extract_and_store",),
    wy.TermNotes: ("propose",),
    wy.Translator: ("draft", "translate_titles"),
}


@pytest.mark.parametrize("mode", ["standard", "three_draft_synthesis"])
def test_no_request_is_made_outside_a_replaced_step(book, tmp_path, mode):
    public = {getattr(wy, name) for name in wy.__all__}
    steps = {item for item in public if isinstance(item, type) and issubclass(item, wy.ModelStep)}
    assert set(WORKFLOW_METHODS) == steps - {wy.ModelStep}
    active = threading.local()

    def replacement(base, names):
        def method(name):
            def call(self, *args, **options):
                active.step = base
                try:
                    return getattr(base, name)(self, *args, **options)
                finally:
                    active.step = None

            return call

        return type(f"My{base.__name__}", (base,), {name: method(name) for name in names})

    model = DisputedBookModel()
    if mode == "three_draft_synthesis":
        model.scripted._answers |= {
            "translation.body": precise_reply,
            "polish.body": precise_reply,
        }
    asked = set()

    def handler(messages, operation, json_mode):
        asked.add((operation, getattr(active, "step", None)))
        return model.scripted.complete(messages, operation=operation)

    model.handler = handler
    workflow(
        model,
        tmp_path,
        review=True,
        steps={base: replacement(base, names) for base, names in WORKFLOW_METHODS.items()},
        translation_mode=mode,
        glossary_note_workers=1,
        annotation_alignment_concurrency=1,
    ).run(book, tmp_path / "out.epub")
    assert {operation for operation, step in asked if step is None} == set()
    unused = wy.PrecisionTranslator if mode == "standard" else wy.Polisher
    assert {step for _, step in asked} == set(WORKFLOW_METHODS) - {unused}
    assert {"review.arbitrate", "review.fix", "autofix.verify", "autofix.fix"} <= {
        operation for operation, _ in asked
    }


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


@pytest.mark.parametrize("readings, word", [("ignore", "強敵"), ("inline", "強敵（とも）")])
def test_readings_apply_to_every_request_about_the_translation(tmp_path, readings, word):
    """Neighbors, following text and looked-up passages are shown like the text itself."""
    ruby = "<ruby>強敵<rt>とも</rt></ruby>"
    page = f"<p>彼は{ruby}と{MATH}を見た。</p><p>{ruby}は強い。</p>"
    book = write_book(tmp_path / "book.epub", {"1.xhtml": page, "2.xhtml": page})
    model = DisputedBookModel("強敵")
    engine = wy.Engine(model, "ja", "zh", readings=readings)
    wy.BookWorkflow(engine, folder=tmp_path / "work").run(book, tmp_path / "out.epub")
    for operation in (
        "translation.body",
        "polish.body",
        "review.scan",
        "review.verify",
        "review.arbitrate",
        "review.fix",
        "autofix.verify",
        "autofix.fix",
    ):
        sent = model.sent(operation)
        assert word in sent and "強敵〘" not in sent, operation
        assert "printed above" in sent, operation
    # The formula's position counts the characters the model was shown.
    for operation in ("review.scan", "review.verify", "review.fix", "autofix.verify"):
        offsets = re.findall(r"source_offset\W+(\d+)", model.sent(operation))
        assert set(offsets) == {str(len(f"彼は{word}と"))}, operation
    # Terms take their reading from the marked hint, so learning them still sees it.
    assert "強敵〘とも〙" in model.sent("glossary.extract")


def test_readings_apply_to_the_text_after_a_polished_batch():
    model = ScriptedModel(answers={"polish.body": lambda m: {"polished": ["润"]}})
    engine = wy.Engine(model, "ja", "zh", readings="ignore")
    engine.polish([wy.Unit("本文。", target="译")], following="強敵〘とも〙が来た。")
    [request] = model.requests
    assert "強敵が来た。" in request["user"] and "〘" not in request["user"]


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
        wy.TermExtractor(model, "ja", "zh", readings="ignore")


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
