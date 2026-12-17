"""Every model step of the built-in workflow works alone, without a project or a book."""

from __future__ import annotations

import json
import re
import threading
import time

import pytest
import wenyi_core as wy
from wenyi_core.llm.configuration import LLMConfig
from wenyi_core.llm.router import RoutedLLMClient
from wenyi_core.steps.reviewer import ReviewOutputError
from wenyi_core.steps.translator import Draft

from tests.engine_fixtures import (
    MARKER,
    ScriptedModel,
    fix_reply,
    numbered,
    parse,
    polish_reply,
    render,
)


def unit(source: str, target: str, **options) -> wy.Unit:
    return wy.Unit(parse(source), target=parse(target), **options)


def translated(source: str, target: str) -> wy.Unit:
    """Build a translation whose objects and styles are the source's own."""
    text, words = parse(source), parse(target)
    objects = {item.data: item for item in text.placeholders}
    styles = {span.data: span.key for span in text.spans}
    return wy.Unit(
        text,
        target=wy.RichText(
            words.text,
            tuple(objects[item.data] for item in words.placeholders),
            tuple(
                wy.Span(span.start, span.end, span.data, styles[span.data]) for span in words.spans
            ),
        ),
    )


# Translation context.


def test_translator_shows_glossary_synopsis_digest_and_style():
    model = ScriptedModel()
    translator = wy.Translator(model, "en", "zh", genre="academic")
    translator.translate(
        ["Alice ran."],
        glossary={"Alice": "爱丽丝"},
        style="Plain.",
        synopsis="A race.",
        digest="She starts.",
    )
    [request] = model.bodies
    for text in ("- Alice → 爱丽丝", "A race.", "She starts.", "Plain."):
        assert text in request["user"]
    assert "academic translator" in request["system"]


def test_terms_with_notes_show_them_where_they_apply():
    model = ScriptedModel()
    glossary = wy.Glossary([wy.Term("Bob", "鲍勃", note="Always formal.")])
    wy.Translator(model, "en", "zh").translate(["Bob sat."], glossary=glossary)
    assert "Always formal." in model.bodies[0]["user"]


def test_titles_are_translated_together():
    model = ScriptedModel(
        answers={
            "translation.title": lambda m: {
                "titles": [f"题{t}" for t in numbered(m[-1]["content"], "[Titles to translate]")]
            }
        }
    )
    translator = wy.Translator(model, "en", "zh")
    assert translator.translate_titles(["One", "Two"], glossary={"One": "一"}) == ["题One", "题Two"]
    assert "- One → 一" in model.requests[0]["user"]
    assert translator.translate_titles([]) == []


def test_many_titles_are_sent_forty_at_a_time_in_order():
    model = ScriptedModel()
    titles = [f"Chapter {index}" for index in range(41)]
    assert wy.Translator(model, "en", "zh").translate_titles(titles) == [f"译{t}" for t in titles]
    assert [request["items"] for request in model.requests] == [titles[:40], titles[40:]]


def test_title_requests_stay_within_the_request_tokens():
    model = ScriptedModel()
    titles = ["夜" * 30] * 3  # 60 tokens each.
    wy.Translator(model, "en", "zh", max_request_tokens=130).translate_titles(titles)
    assert [len(request["items"]) for request in model.requests] == [2, 1]


def test_a_wrong_number_of_titles_is_counted_for_its_own_request():
    def reply(messages):
        titles = numbered(messages[-1]["content"], "[Titles to translate]")
        return {"titles": titles if len(titles) == 40 else titles[:-1]}

    model = ScriptedModel(answers={"translation.title": reply})
    with pytest.raises(wy.TitleOutputError) as raised:
        wy.Translator(model, "en", "zh").translate_titles([f"T{index}" for index in range(45)])
    assert (raised.value.expected, raised.value.actual) == (5, 4)


# Glossary.


def test_glossary_keeps_the_first_mapping_unless_told_otherwise():
    glossary = wy.Glossary({"Alice": "爱丽丝"})
    assert glossary.add("Bob", "鲍勃", type="person", aliases=["Bobby"])
    assert not glossary.add("Alice", "艾丽斯")
    glossary.set("Alice", "艾丽斯")
    assert [(term.source, term.target) for term in glossary] == [
        ("Alice", "艾丽斯"),
        ("Bob", "鲍勃"),
    ]
    assert [term.source for term in glossary.matching(["Bobby came."])] == ["Bob"]
    assert [term.source for term in glossary.matching([wy.Unit("Alice!")])] == ["Alice"]
    glossary.remove("Alice")
    assert "Alice" not in glossary and len(glossary) == 1 and glossary.get("Alice") is None
    with pytest.raises(ValueError, match="source and a target"):
        glossary.add("X", " ")
    with pytest.raises(TypeError, match="not both"):
        glossary.add(wy.Term("X", "Y"), "Z")


def test_extractor_proposes_terms_without_storing_them():
    model = ScriptedModel(
        answers={
            "glossary.extract": lambda m: {
                "terms": [
                    {"source": "Alice", "target": "爱丽丝", "type": "person", "scope": "stable"},
                    {"source": "today", "target": "今天", "scope": "contextual"},
                ]
            }
        }
    )
    extractor = wy.TermExtractor(model, "en", "zh", instructions="Only people.")
    glossary = wy.Glossary({"Bob": "鲍勃"})
    found = extractor.extract(
        [unit("Alice ran.", "爱丽丝跑了。"), wy.Unit("later")], known=glossary
    )
    assert [(term.source, term.target) for term in found] == [("Alice", "爱丽丝")]
    assert len(glossary) == 1
    [request] = model.requests
    assert "Only people." in request["system"]
    assert "- Bob → 鲍勃" in request["user"] and "later" not in request["user"]
    assert extractor.extract([wy.Unit("not translated")]) == []
    assert len(model.requests) == 1


def test_extractor_prefers_how_a_term_was_first_translated():
    model = ScriptedModel(
        answers={
            "glossary.extract": lambda m: {
                "terms": [{"source": "Alice", "target": "艾丽斯", "scope": "stable"}]
            },
            "glossary.align_history": lambda m: {
                "terms": [{"source": "Alice", "target": "爱丽丝"}]
            },
        }
    )
    [term] = wy.TermExtractor(model, "en", "zh").extract(
        [unit("Alice ran.", "艾丽斯跑了。")], history=[unit("Alice sat.", "爱丽丝坐下。")]
    )
    assert term.target == "爱丽丝"


def test_notes_collect_supported_facts():
    def reply(messages):
        ref = re.search(r'"ref": ?"([^"]+)"', messages[-1]["content"])
        return {"updates": [{"text": "Keeps the lighthouse.", "refs": [ref[1] if ref else ""]}]}

    model = ScriptedModel(answers={"glossary.note": reply})
    notes = wy.TermNotes(model, "en", "zh")
    term = wy.Term("Alice", "爱丽丝")
    updated = notes.update(term, [unit("Alice keeps the light.", "爱丽丝看守灯塔。")])
    assert "Keeps the lighthouse." in updated.note
    assert term.note == ""
    assert notes.update(term, [unit("Nobody.", "没有人。")]) is term


# Polishing.


def test_polisher_keeps_objects_and_releases_styles():
    model = ScriptedModel(answers={"polish.body": polish_reply(lambda text: f"{text}啊")})
    units = [translated("Hi <i>{x}</i> you", "嗨<i>{x}</i>你"), unit("Yes", "是")]
    out = wy.Polisher(model, "en", "zh", system="Make it punchy.").polish(
        units, glossary={"Hi": "嗨"}, style="Short."
    )
    assert [str(item) for item in out] == ["嗨{x}你啊", "是啊"]
    assert [item.data for item in out[0].unresolved] == ["i"]
    [request] = model.requests
    assert request["system"].startswith("Make it punchy.") and '{"polished":' in request["system"]
    assert "{x}" not in request["user"] and MARKER.search(request["user"])


@pytest.mark.parametrize("reply", [{"polished": ["only one"]}, {"polished": ["", ""]}, "no json"])
def test_unusable_polish_changes_nothing(reply):
    model = ScriptedModel(answers={"polish.body": lambda m: reply})
    units = [translated("<i>A</i>", "<i>甲</i>"), unit("B", "乙")]
    assert wy.Polisher(model, "en", "zh").polish(units) == [item.target for item in units]


def test_polisher_needs_a_translation_and_can_continue_a_conversation():
    model = ScriptedModel(
        answers={"polish.body": lambda m: {"polished": ["精修"] if len(m) == 4 else ["x"]}}
    )
    polisher = wy.Polisher(model, "en", "zh", instructions="Be brief.")
    with pytest.raises(ValueError, match="Nothing to polish"):
        polisher.polish([wy.Unit("A")])
    draft = wy.Translator(model, "en", "zh").draft(["A word.", "42"])
    assert draft.targets == ("译A word.", "42") and draft.indices == (0,)
    assert polisher.refine(draft, ["A word.", "42"]) == ["精修", "42"]
    assert "Be brief." in model.requests[-1]["user"]
    assert polisher.refine(Draft(("甲",)), ["A"]) == ["x"]


# Review.


def review_reply(issues):
    def reply(messages):
        pairs = re.findall(r"^\[\d+\] Source: ", messages[-1]["content"], re.M)
        return {
            "issues": issues,
            "glossary_alerts": [],
            "reviewed_segments": len(pairs),
            "complete": True,
        }

    return reply


def test_reviewer_reports_issues_in_reader_terms():
    captured: dict[str, str] = {}

    def reply(messages):
        marker = MARKER.search(messages[-1]["content"])
        captured["marker"] = marker[0] if marker else ""
        return review_reply(
            [
                {"index": 1, "type": "missing", "detail": "d", "suggestion": "s"},
                {
                    "index": 0,
                    "type": "mistranslation",
                    "detail": f"{captured['marker']} is wrong",
                    "suggestion": f"你好{captured['marker']}",
                },
            ]
        )(messages)

    model = ScriptedModel(answers={"review.scan": reply})
    issues = wy.Reviewer(model, "en", "zh").review(
        [translated("Hi {x}", "嗨{x}"), unit("Bye", "再见")], glossary={"Hi": "你好"}
    )
    assert issues == [
        wy.Issue(0, "mistranslation", "{x} is wrong", "你好{x}"),
        wy.Issue(1, "missing", "d", "s"),
    ]
    with pytest.raises(ValueError, match="Nothing to review"):
        wy.Reviewer(model, "en", "zh").review([wy.Unit("A")])


def test_incomplete_review_is_an_error_not_a_clean_result():
    model = ScriptedModel(answers={"review.scan": lambda m: {"issues": []}})
    with pytest.raises(ReviewOutputError):
        wy.Reviewer(model, "en", "zh").review([unit("A", "甲")])
    assert wy.Reviewer(model, "en", "zh").review([]) == []


def test_reviser_changes_only_units_with_issues_and_restores_objects():
    model = ScriptedModel(
        answers={"review.fix": fix_reply(lambda user: "你好" + MARKER.findall(user)[0])}
    )
    units = [unit("One", "一"), translated("Hi {x}", "嗨{x}"), unit("Two", "二")]
    out = wy.Reviser(model, "en", "zh").revise(units, [wy.Issue(1, "missing", "d", "s")])
    assert [str(item) for item in out] == ["一", "你好{x}", "二"]
    assert len(model.requests) == 1
    with pytest.raises(ValueError, match="outside the 3 units"):
        wy.Reviser(model, "en", "zh").revise(units, [wy.Issue(3, "missing", "d", "s")])


def test_reviser_keeps_the_translation_when_the_reply_breaks_the_protocol(caplog):
    model = ScriptedModel(answers={"review.fix": lambda m: {"replacement": "x"}})
    units = [unit("One", "一")]
    out = wy.Reviser(model, "en", "zh").revise(units, [wy.Issue(0, "missing", "d", "s")])
    assert [str(item) for item in out] == ["一"]
    assert "Kept the translation of unit 0" in caplog.text


def evidence_reply(verdicts):
    """Confirm or dismiss candidates by their detail, after asking for evidence once."""

    def reply(messages):
        user = messages[1]["content"]
        if len(messages) == 2:
            arguments = {"query": "Alice", "selectors": ["first"]}
            request = {"request_id": "r", "tool": "term_occurrences", "arguments": arguments}
            return {"action": "request_evidence", "requests": [request], "complete": False}
        candidates = re.findall(r'"detail": "([^"]+)".*?"candidate_id": "([^"]+)"', user, re.S)
        return {
            "action": "final",
            "decisions": [
                {
                    "candidate_id": identity,
                    "verdict": "confirmed" if detail in verdicts else "dismissed",
                    "detail": detail,
                    "suggestion": verdicts.get(detail, ""),
                    "reason": "seen",
                    "consistency": {
                        "subject_source": "Alice",
                        "kind": "term",
                        "proposed_value": verdicts[detail],
                    }
                    if detail in verdicts
                    else {},
                    "evidence_refs": [],
                }
                for detail, identity in candidates
            ],
            "new_issues": [],
            "complete": True,
        }

    return reply


def test_findings_are_checked_against_the_whole_work_and_conflicts_settled():
    def arbitrate(messages):
        conflict = re.search(r'"conflict_id": "([^"]+)"', messages[1]["content"])
        assert conflict is not None
        return {
            "action": "final",
            "conflict_id": conflict[1],
            "status": "suggested",
            "recommended_value": "爱丽丝",
            "reason": "first use",
            "evidence_refs": [],
            "complete": True,
        }

    model = ScriptedModel(
        answers={
            "review.verify": evidence_reply({"a": "爱丽丝", "b": "艾丽斯"}),
            "review.arbitrate": arbitrate,
        }
    )
    units = [
        unit("Alice ran.", "爱丽丝跑。", group="one"),
        wy.Unit("", target=""),
        unit("Alice sat.", "艾丽斯坐。", group="two"),
        unit("Alice lay.", "她躺下。", group="two"),
    ]
    found = [
        wy.Issue(0, "terminology", "a", "x"),
        wy.Issue(3, "terminology", "b", "y"),
        wy.Issue(2, "missing", "false alarm", "z"),
    ]
    confirmed = wy.EvidenceReviewer(model, "en", "zh", instructions="Be strict.").verify(
        units, found, glossary={"Alice": "爱丽丝"}
    )
    assert [(issue.index, issue.type) for issue in confirmed] == [
        (0, "terminology"),
        (3, "terminology"),
    ]
    assert all("爱丽丝" in issue.suggestion for issue in confirmed)
    assert all(issue.evidence for issue in confirmed)
    operations = [request["operation"] for request in model.requests]
    assert operations.count("review.arbitrate") == 1
    assert all("Be strict." in request["system"] for request in model.requests)


def test_no_findings_need_no_evidence():
    assert wy.EvidenceReviewer(ScriptedModel(), "en", "zh").verify([unit("A", "甲")], []) == []


# Understanding, precision and language detection.


def test_analyst_turns_source_text_into_reusable_context():
    model = ScriptedModel(
        answers={
            "analysis.style": lambda m: {"genre": "novel", "tone": "calm", "characters": []},
            "synopsis.chapter": lambda m: "She leaves.",
            "synopsis.book": lambda m: "A journey.",
        }
    )
    analyst = wy.Analyst(model, "en", "zh", instructions="Focus on dialogue.")
    digest = analyst.digest_chapter("Alice left.")
    brief = analyst.style_brief(analyst.analyze("Alice left.", [digest]))
    assert (digest, brief) == ("She leaves.", "Genre: novel\nTone: calm")
    assert analyst.book_synopsis([digest], brief) == "A journey."
    assert all("Focus on dialogue." in request["system"] for request in model.requests)
    with pytest.raises(TypeError, match="instructions"):
        wy.Analyst(model, "en", "zh", system="x")


def test_precision_translator_merges_three_drafts_and_restores_objects():
    def packet(messages):
        found = re.search(r"\{.*\}", messages[1]["content"], re.S)
        assert found is not None
        return json.loads(found[0])["sources"]

    model = ScriptedModel(
        answers={
            "translation.body": lambda m: {"translations": [f"稿{text}" for text in packet(m)]},
            "polish.body": lambda m: {"translations": [f"终{text}" for text in packet(m)]},
        }
    )
    translator = wy.PrecisionTranslator(model, "en", "zh", instructions="Be bold.")
    out = translator.translate([parse("Hi {x}"), "42"], context="前文", following="Next")
    assert [str(item) for item in out] == ["终Hi {x}", "42"]
    operations = [request["operation"] for request in model.requests]
    assert operations == ["translation.body"] * 3 + ["polish.body"]
    assert all("Be bold." in request["system"] for request in model.requests)
    assert translator.translate([]) == []


@pytest.mark.parametrize(
    "answer, code",
    [
        ({"language": "JA"}, "ja"),
        # Languages without a built-in profile are still recognized, for generic guidance.
        ({"language": "th"}, "th"),
        ({"language": "Thai"}, "th"),
        ({"language": "xx"}, ""),
        ([], ""),
    ],
)
def test_language_detection_returns_recognized_codes_only(answer, code):
    model = ScriptedModel(answers={"language.detect": lambda m: answer})
    assert wy.detect_language(model, "text" * 1000) == code
    assert len(model.requests[0]["user"]) == 1500


# Your own steps, models and concurrency.


def test_configured_workflows_still_reject_unknown_operations():
    client = RoutedLLMClient(LLMConfig.model_validate({"preset": "fake"}))
    with pytest.raises(ValueError, match="Unknown model operation"):
        client.ask("x", label="typo.step")


def test_parallel_keeps_order_whatever_finishes_first():
    def work(number: int) -> int:
        time.sleep(0.002 * (5 - number))
        return number * 10

    assert list(wy.parallel(work, range(5), max_workers=5)) == [(n, n * 10) for n in range(5)]
    assert list(wy.parallel(work, [])) == []
    with pytest.raises(ValueError, match="at least 1"):
        list(wy.parallel(work, [1], max_workers=0))


class BudgetStop(BaseException):
    """Like the stops a model client raises, which are deliberately not Exceptions."""


@pytest.mark.parametrize("failure", [RuntimeError, BudgetStop])
def test_parallel_delivers_running_calls_and_starts_no_more_after_an_error(failure):
    started, both = [], threading.Barrier(3)

    def work(number: int) -> int:
        started.append(number)
        if number < 3:
            both.wait(5)  # Three calls are certainly running when the second one fails.
        if number == 1:
            raise failure("no balance")
        return number

    delivered = []
    with pytest.raises(failure, match="no balance"):
        for _, result in wy.parallel(work, range(500), max_workers=3):
            delivered.append(result)
    assert delivered[:2] == [0, 2]
    assert len(started) < 20


def test_parallel_does_not_run_far_ahead_of_the_loop():
    started = []
    results = wy.parallel(lambda number: started.append(number), range(500), max_workers=2)
    next(results)
    time.sleep(0.05)
    assert len(started) <= 6


def test_leaving_a_parallel_loop_cancels_waiting_calls():
    started = []
    release = threading.Event()

    def work(number: int) -> int:
        started.append(number)
        if number:
            release.wait(5)
        return number

    results = wy.parallel(work, range(50), max_workers=2)
    assert next(results) == (0, 0)
    threading.Timer(0.05, release.set).start()
    del results  # Like leaving a for loop early.
    assert len(started) < 50


def test_project_stores_terms_and_your_own_values(tmp_path):
    path = tmp_path / "p.wenyi"
    with wy.Project(path, [wy.Unit("Alice ran.")]) as project:
        glossary = project.glossary
        assert glossary.add("Alice", "爱丽丝", aliases=["Al"], note="keeper")
        glossary.add("Bob", "鲍勃")
        glossary.set("Alice", "艾丽斯")
        glossary.remove("Bob")
        project.data["synopsis"] = {"text": "A journey.", "parts": [1, 2]}
        project.data["draft"] = 1
        del project.data["draft"]
    with wy.Project(path) as project:
        assert [(term.source, term.target) for term in project.glossary] == [("Alice", "艾丽斯")]
        assert dict(project.data) == {"synopsis": {"text": "A journey.", "parts": [1, 2]}}
        assert len(project.data) == 1 and "draft" not in project.data
        assert project.data.get("missing") is None
        with pytest.raises(KeyError):
            del project.data["missing"]
        with pytest.raises(TypeError, match="plain JSON"):
            project.data["bad"] = (1, 2)


def test_render_helper_matches_the_fixture_markup():
    assert render(parse("a <i>{x}</i>")) == "a <i>{x}</i>"
