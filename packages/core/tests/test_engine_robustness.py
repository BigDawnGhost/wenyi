"""Mistakes that would silently corrupt a translation or lose paid work."""

from __future__ import annotations

import json
import re

import pytest
import wenyi_core as wy
from wenyi_core.llm.connection import connect_models
from wenyi_core.steps.translator import Draft

from tests.engine_fixtures import MARKER, ScriptedModel, fix_reply, parse, polish_reply, render

VARIABLE = r"\{\w+\}"


def game(source: str, target: wy.RichText | str) -> wy.Unit:
    return wy.Unit(wy.protect(source, VARIABLE), target=target)


# Translations built by hand or by another tool.


@pytest.mark.parametrize(
    "source, target",
    [
        ("{player} defeated {boss}!", "{boss}被{player}打败了!"),
        ("{name} lost {name}'s hat.", "{name}弄丢了{name}的帽子。"),
        ("Hi {x}", "{x}，你好，{x}"),  # A variable the translation uses once more.
        ("Hi", "你好{extra}"),
    ],
)
def test_independent_translations_keep_every_variable_through_a_correction(source, target):
    unit = game(source, wy.protect(target, VARIABLE))
    assert str(unit.target) == target

    def rewrite(user: str) -> str:
        current = re.split(r"\[Complete current .* translation\]\n", user)[1].split("\n\n")[0]
        return "新" + "".join(MARKER.findall(current))

    model = ScriptedModel(answers={"review.fix": fix_reply(rewrite)})
    [out] = wy.Reviser(model, "en", "zh").revise([unit], [wy.Issue(0, "missing", "d", "s")])
    assert str(out) == "新" + "".join(re.findall(VARIABLE, target))
    assert not [item for item in out.unresolved if isinstance(item, wy.Placeholder)]


def test_plain_strings_recognize_the_variables_they_contain():
    unit = game("Hello {player}, {coins} coins", "你好，{player}！你有{coins}枚")
    assert unit.output.unresolved == ()
    assert str(unit.output.with_fallback()) == "你好，{player}！你有{coins}枚"
    partly = game("Hello {player}, {coins} coins", "你好，{player}！")
    assert str(partly.output.with_fallback()) == "你好，{player}！{coins}"
    word = wy.Unit(wy.RichTextBuilder().text("Let ").placeholder("x").build(), target="fox 设 x")
    assert str(word.output) == "fox 设 x" and len(word.output.placeholders) == 1


def test_rendering_without_a_lost_variable_is_logged(caplog):
    unit = game("Hi {x}", "你好")
    assert str(unit.output) == "你好"
    assert "without 1 of its objects" in caplog.text


def test_polishing_that_loses_a_variable_is_not_used(caplog):
    model = ScriptedModel(answers={"polish.body": polish_reply(lambda t: MARKER.sub("", t) + "!")})
    units = [game("Hi {x}", "你好{x}"), game("Bye", "再见")]
    assert [str(text) for text in wy.Polisher(model, "en", "zh").polish(units)] == [
        "你好{x}",
        "再见!",
    ]
    assert "lost an object" in caplog.text


# A failed request is not a finished step.


class Offline(ScriptedModel):
    def complete(self, messages, **options):
        raise ConnectionError("no route to host")


def test_failed_requests_raise_instead_of_returning_the_old_text(tmp_path):
    model = Offline()
    unit = wy.Unit(parse("A <i>b</i>"), target="甲乙")
    failing = [
        lambda: wy.Polisher(model, "en", "zh").polish([unit]),
        lambda: wy.Aligner(model, "en", "zh").align([unit], [unit.output]),
        lambda: wy.TermExtractor(model, "en", "zh").extract([unit]),
        lambda: wy.Analyst(model, "en", "zh").digest_chapter("Text."),
        lambda: wy.Analyst(model, "en", "zh").book_synopsis(["Digest."]),
        lambda: wy.Reviewer(model, "en", "zh").review([unit]),
    ]
    for call in failing:
        with pytest.raises(ConnectionError):
            call()
    with wy.Project(tmp_path / "p.wenyi", [wy.Unit("A")]) as project:
        project.pending("translate")[0].save(["甲"])
        with pytest.raises(ConnectionError):
            for batch in project.pending("polish"):
                batch.save(wy.Polisher(model, "en", "zh").polish(batch))
        assert len(project.pending("polish")) == 1


def test_unusable_replies_still_fall_back():
    model = ScriptedModel(
        locate=lambda payload: {},
        answers={"polish.body": lambda m: "not json", "glossary.extract": lambda m: "not json"},
    )
    unit = wy.Unit(parse("A <i>b</i>"), target="甲乙")
    assert wy.Polisher(model, "en", "zh").polish([unit]) == [unit.target]
    assert wy.Aligner(model, "en", "zh").align([unit], ["甲乙"])[0].unresolved
    assert wy.TermExtractor(model, "en", "zh").extract([unit]) == []


# Steps keep their order.


def advance(project: wy.Project, step: str, mark: str, **options) -> None:
    for batch in project.pending(step, **options):
        batch.save([f"{unit.output}{mark}" for unit in batch])


def test_a_step_with_nothing_to_do_at_first_keeps_its_place(tmp_path):
    units = [wy.Unit("a", group="1"), wy.Unit("long", group="2")]
    with wy.Project(tmp_path / "p.wenyi", units) as project:
        advance(project, "translate", "1")
        for group in ("1", "2"):
            here = lambda unit, group=group: unit.group == group  # noqa: E731
            advance(project, "polish", "2", where=lambda u: here(u) and len(str(u.text)) > 2)
            advance(project, "review", "3", where=here)
        assert [str(unit.output) for unit in project.units()] == ["a13", "long123"]


def test_declared_steps_fix_the_order_and_catch_misspellings(tmp_path):
    path = tmp_path / "p.wenyi"
    steps = ("translate", "polish", "review")
    with wy.Project(path, [wy.Unit("a")], steps=steps) as project:
        assert len(project.pending("review")) == 1  # Asking early does not reorder anything.
        advance(project, "translate", "1")
        advance(project, "review", "3")
        with pytest.raises(ValueError, match="Unknown step 'polsih'"):
            project.pending("polsih")
        assert project.redo("translate") == 1
        advance(project, "translate", "1")
        advance(project, "polish", "2")
        advance(project, "review", "3")
        assert str(project.units()[0].output) == "a123"
    with pytest.raises(ValueError, match="in that order"):
        wy.Project(path, steps=("review", "translate", "polish"))


def test_a_declared_step_can_be_inserted_between_finished_ones(tmp_path):
    path = tmp_path / "p.wenyi"
    with wy.Project(path, [wy.Unit("a"), wy.Unit("b")], steps=("translate", "review")) as project:
        advance(project, "translate", "1")
        advance(project, "review", "3")
    with wy.Project(path, steps=("translate", "polish", "review")) as project:
        assert [str(unit.output) for unit in project.units()] == ["a13", "b13"]
        assert [str(unit.output) for unit in project.units("translate")] == ["a1", "b1"]
        [batch] = project.pending("polish")
        assert [str(text) for text in batch.targets] == ["a1", "b1"]


def test_discarding_later_results_is_never_silent(tmp_path, caplog):
    with wy.Project(tmp_path / "p.wenyi", [wy.Unit("a")]) as project:
        [batch] = project.pending("translate")
        batch.save(["1"])
        advance(project, "polish", "2")
        assert not caplog.text
        batch.save(["9"])
        assert "'translate' discarded 1 results of later steps" in caplog.text


def test_everyone_sees_the_same_project_glossary(tmp_path):
    with wy.Project(tmp_path / "p.wenyi", [wy.Unit("a")]) as project:
        mine = project.glossary
        assert project.glossary.add("Alice", "爱丽丝")
        assert not mine.add("Alice", "艾丽斯")
        assert [term.target for term in mine] == ["爱丽丝"]


def test_batches_know_where_they_are(tmp_path):
    units = [wy.Unit(text, group=text[0]) for text in ("a1", "a2", "b1")]
    with wy.Project(tmp_path / "p.wenyi", units) as project:
        assert [batch.positions for batch in project.pending("t")] == [(0, 1), (2,)]


def test_better_hints_do_not_cost_a_new_translation(tmp_path):
    def unit(hint: str) -> wy.Unit:
        return wy.Unit(wy.RichTextBuilder().text("Hi ").placeholder("{x}", hint=hint).build())

    path = tmp_path / "p.wenyi"
    with wy.Project(path, [unit("")]) as project:
        advance(project, "t", "!")
    with wy.Project(path, [unit("the player")]) as project:
        assert project.pending("t") == []
        assert str(project.units()[0].output) == "Hi {x}!"


# Text that looks like something internal.


def test_tortoise_shell_brackets_are_ordinary_punctuation():
    model = ScriptedModel(lambda text: text)
    texts = ["これは〘重要〙な話です。", "〘12〙"]
    for step in (
        wy.Translator(model, "ja", "zh"),
        wy.Translator(model, "ja", "zh", readings="ignore"),
    ):
        assert [str(text) for text in step.translate(texts)] == texts


def test_files_containing_the_object_character_survive(tmp_path):
    path, out = tmp_path / "in.txt", tmp_path / "out.txt"
    path.write_text("Before ￼ after.\n\nPlain.", encoding="utf-8")
    units = wy.read(path)
    model = ScriptedModel(lambda text: f"译{text}")
    with wy.Project(tmp_path / "p.wenyi", units) as project:
        for batch in project.pending("translate"):
            batch.save(wy.Translator(model, "en", "zh").translate(batch))
        wy.write(project.units(), out, original=path, target="zh")
    assert "译Before ￼ after." in out.read_text(encoding="utf-8")


# Oversized paragraphs.


@pytest.mark.parametrize(
    "source, limit",
    [
        ("word " * 60, 20),  # No punctuation to split at.
        ("The value is 3.14159 and 2.71828 and 1.41421 today. " * 6, 12),
        ("First line here\nSecond line here\nThird line here\n" * 4, 12),
    ],
)
@pytest.mark.parametrize("target", ["fr", "zh"])
def test_splitting_changes_nothing_but_the_words(source, limit, target):
    model = ScriptedModel(lambda text: text.strip())
    [out] = wy.Translator(model, "en", target, max_request_tokens=limit).translate([source.strip()])
    assert len(model.bodies) > 1
    assert str(out) == source.strip()


def test_context_between_parts_does_not_show_markers():
    source = wy.protect("{a} starts here now. " + "More words follow after. " * 6, VARIABLE)
    model = ScriptedModel()
    wy.Translator(model, "en", "zh", max_request_tokens=12).translate([source])
    contexts = [request["context"] for request in model.bodies[1:]]
    assert contexts and not any(MARKER.search(context) for context in contexts)


def test_objects_between_numbers_stay_put_when_the_text_is_split():
    source = wy.protect("Words come first in here. 5 6 {x} 7 8. Words come last in here.", VARIABLE)
    model = ScriptedModel(lambda text: text.strip())
    [out] = wy.Translator(model, "en", "fr", max_request_tokens=8).translate([source])
    assert out.unresolved == () and "{x}" in str(out)


def test_a_lost_object_returns_to_its_side_of_a_neighbour():
    source = wy.protect("{a}{b} points", VARIABLE)
    target = wy.RichText("￼分", source.placeholders[1:], unresolved=source.placeholders[:1])

    def locate(payload):
        marker = payload["markers"][0]
        return {"id": payload["id"], "search": "分", "replacement": f"{marker}分"}

    [out] = wy.Aligner(ScriptedModel(locate=locate), "en", "zh").align([source], [target])
    assert str(out) == "{a}{b}分"


# Prompts and errors.


def test_custom_wording_reaches_titles_history_and_continued_polishing():
    model = ScriptedModel(
        answers={
            "translation.title": lambda m: {"titles": ["题"]},
            "polish.body": lambda m: {"polished": ["精"]},
            "glossary.extract": lambda m: {
                "terms": [{"source": "Alice", "target": "艾", "scope": "stable"}]
            },
            "glossary.align_history": lambda m: {"terms": []},
        }
    )
    wy.Translator(model, "en", "zh", instructions="MINE").translate_titles(["One"])
    assert "MINE" in model.requests[-1]["system"]
    draft = Draft(
        ("甲",),
        [{"role": role, "content": "x"} for role in ("system", "user", "assistant")],
        (0,),
    )
    wy.Polisher(model, "en", "zh", system="OWN").refine(draft, ["A"])
    assert model.requests[-1]["system"].startswith("OWN")
    units = [wy.Unit("Alice ran.", target="艾跑。")]
    wy.TermExtractor(model, "en", "zh", instructions="MINE").extract(units, history=units)
    assert all("MINE" in request["system"] for request in model.requests[-2:])


def test_an_unusable_history_reply_costs_only_the_unclear_terms(caplog):
    terms = [{"source": s, "target": t, "scope": "stable"} for s, t in (("Al", "艾"), ("Bo", "博"))]
    model = ScriptedModel(
        answers={
            "glossary.extract": lambda m: {"terms": terms},
            "glossary.align_history": lambda m: "not json",
        }
    )
    found = wy.TermExtractor(model, "en", "zh").extract(
        [wy.Unit("Al met Bo.", target="艾见博。")], history=[wy.Unit("Al sat.", target="阿尔坐。")]
    )
    assert [term.source for term in found] == ["Bo"]
    assert "unclear first use" in caplog.text


def test_a_single_text_or_an_impossible_language_pair_is_refused():
    model = ScriptedModel()
    for call in (
        lambda: wy.Translator(model, "en", "zh").translate("Hello"),
        lambda: wy.Glossary({"a": "b"}).matching("Alice went home"),
        lambda: wy.PrecisionTranslator(model, "en", "zh").translate("Hello"),
    ):
        with pytest.raises(TypeError, match="Pass a list"):
            call()
    with pytest.raises(ValueError, match="both zh"):
        wy.Translator(model, "zh", "zh-CN")
    with pytest.raises(ValueError, match="not-a-language") as caught:
        wy.Translator(model, "en", "not-a-language")
    assert "\n" not in str(caught.value)


# Checking findings.


def verdict(messages):
    ids = re.findall(r'"candidate_id": "([^"]+)"', messages[1]["content"])
    return {
        "action": "final",
        "decisions": [
            {"candidate_id": i, "verdict": "confirmed", "detail": "d", "suggestion": "s"}
            | {"reason": "", "consistency": {}, "evidence_refs": []}
            for i in ids
        ],
        "new_issues": [],
        "complete": True,
    }


def test_unchecked_findings_are_marked_and_bad_positions_explained(caplog):
    units = [wy.Unit("", target="多余"), wy.Unit("A", target="甲")]
    issues = [wy.Issue(1, "missing", "d", "s"), wy.Issue(0, "added", "d", "s")]
    good = wy.EvidenceReviewer(ScriptedModel(answers={"review.verify": verdict}), "en", "zh")
    assert [(i.index, i.verified) for i in good.verify(units, issues)] == [(0, False), (1, True)]
    bad = wy.EvidenceReviewer(ScriptedModel(answers={"review.verify": lambda m: "?"}), "en", "zh")
    assert bad.verify(units, issues) == sorted(issues, key=lambda issue: issue.index)
    assert "Could not verify 1 findings" in caplog.text
    with pytest.raises(ValueError, match="Issue index 9 is outside the 2 units"):
        good.verify(units, [wy.Issue(9, "missing", "d", "s")])
    assert good.languages == ("en", "zh")


def test_finished_checks_survive_a_failing_one(tmp_path):
    units = [wy.Unit(f"Line {n}. " + "word " * 1500, target="行", group=str(n)) for n in range(4)]
    issues = [wy.Issue(n, "missing", "d", "s") for n in range(4)]

    def flaky(messages):
        if "Line 2" in messages[1]["content"]:
            raise ConnectionError("reset")
        return verdict(messages)

    with wy.Project(tmp_path / "p.wenyi", units) as project:
        first = ScriptedModel(answers={"review.verify": flaky})
        with pytest.raises(ConnectionError):
            wy.EvidenceReviewer(first, "en", "zh").verify(
                units, issues, cache=project.data, max_workers=1
            )
        second = ScriptedModel(answers={"review.verify": verdict})
        found = wy.EvidenceReviewer(second, "en", "zh").verify(units, issues, cache=project.data)
    assert all(issue.verified for issue in found) and len(found) == 4
    # The last check either ran beside the failing one or was never started.
    assert len(second.requests) in (1, 2)


def test_corrections_need_a_translation_only_where_an_issue_points(caplog):
    model = ScriptedModel(answers={"review.fix": fix_reply(lambda user: "改")})
    units = [wy.Unit("code"), wy.Unit("A", target="甲"), wy.Unit("B", target="")]
    issues = [wy.Issue(1, "missing", "d", "s"), wy.Issue(2, "missing", "d", "s")]
    out = wy.Reviser(model, "en", "zh").revise(units, issues)
    assert [str(text) for text in out] == ["code", "改", ""]
    assert "Cannot correct unit 2" in caplog.text
    with pytest.raises(ValueError, match="no translation"):
        wy.Reviser(model, "en", "zh").revise(units, [wy.Issue(0, "missing", "d", "s")])


def test_output_limit_applies_to_own_steps(monkeypatch):
    client = connect_models(wy.Model("openai-compatible/m", base_url="https://x.invalid/v1"))
    limits = []
    monkeypatch.setattr(
        client,
        "_complete",
        lambda messages, route, **options: limits.append(route.max_output_tokens) or "{}",
    )
    client.complete([], operation="my.step", max_tokens=77)
    client.complete([], operation="my.step")
    assert limits[0] == 77 and limits[1] != 77


def test_round_trip_helper_is_consistent():
    assert render(parse("<i>a</i>{x}")) == "<i>a</i>{x}"
    assert json.loads(json.dumps({"a": 1})) == {"a": 1}
