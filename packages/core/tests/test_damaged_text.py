"""Providers sometimes cut a character in half: U+FFFD in a reply stands for lost bytes."""

from __future__ import annotations

import json
import re

import pytest
import wenyi_core as wy
from wenyi_core.config import Config
from wenyi_core.steps.translator import AlignmentError

from tests.engine_fixtures import ScriptedModel, fix_reply, numbered, parse, polish_reply

LOST = "\ufffd"


def damaging(text: str, *, times: int = 99, **options) -> ScriptedModel:
    """Damage the translation of everything that contains ``text``, the first few ``times``."""
    left = times

    def translate(source: str) -> str:
        nonlocal left
        if text in source and left > 0:
            left -= 1
            return f"译{LOST}{LOST}"
        return f"译{source}"

    return ScriptedModel(translate, **options)


def engine(model: ScriptedModel) -> wy.Engine:
    return wy.Engine(model, "en", "zh")


def workflow_translator(model: ScriptedModel) -> wy.Translator:
    return wy.Translator.from_config(model, Config(source_lang="en", target_lang="zh"))


def test_only_the_damaged_paragraph_is_asked_for_again():
    model = damaging("Bob", times=1)
    out = engine(model).translate(["Alice left.", "Bob stayed.", "Carol ran."])
    assert [str(text) for text in out] == ["译Alice left.", "译Bob stayed.", "译Carol ran."]
    first, second = model.bodies
    assert [len(first["items"]), second["items"]] == [3, ["Bob stayed."]]
    assert second["following"] == '"Carol ran."'


def test_an_undamaged_reply_is_sent_and_kept_as_before():
    model = ScriptedModel()
    draft = workflow_translator(model).draft(["Alice left.", "Bob stayed."])
    assert draft.conversation is not None and len(model.bodies) == 1


def test_text_that_stays_damaged_is_not_returned_as_a_translation():
    model = damaging("Bob")
    with pytest.raises(wy.TranslationError, match="U\\+FFFD"):
        engine(model).translate(["Alice left.", "Bob stayed."])
    assert len(model.bodies) == 1 + 3


def test_text_that_stays_damaged_does_not_stop_a_book(caplog):
    """A character the model cannot write would otherwise stop it at the same place every time."""
    draft = workflow_translator(damaging("Bob")).draft(["Alice left.", "Bob stayed."])
    assert draft.targets == ("译Alice left.", f"译{LOST}{LOST}")
    assert draft.conversation is None  # It shows the damaged text, so polishing starts afresh.
    assert "damaged characters" in caplog.text


def test_a_reply_that_is_unusable_when_asked_again_does_not_stop_a_book():
    replies = iter([[f"译{LOST}"], [], ["译文"]])
    model = ScriptedModel(
        answers={"translation.body": lambda messages: {"translations": next(replies)}}
    )
    draft = workflow_translator(model).draft(["Bob stayed."])
    assert draft.targets == ("译文",)


def test_a_step_of_your_own_reports_damaged_text():
    with pytest.raises(AlignmentError, match="U\\+FFFD"):
        wy.Translator(damaging("Bob"), "en", "zh").draft(["Bob stayed."])


def test_a_source_that_shows_the_character_may_keep_it():
    model = ScriptedModel(lambda source: f"译{source}")
    [out] = engine(model).translate([f"Bob {LOST} stayed."])
    assert str(out) == f"译Bob {LOST} stayed." and len(model.bodies) == 1


def test_titles_are_asked_for_again_too(caplog):
    titles = [wy.Unit(text, group="titles", role="title") for text in ("One", "Two", "Three")]
    model = damaging("Two", times=1)
    out = engine(model).translate(titles)
    assert [str(title) for title in out] == ["译One", "译Two", "译Three"]
    assert [request["items"] for request in model.requests] == [["One", "Two", "Three"], ["Two"]]
    with pytest.raises(wy.TranslationError, match="U\\+FFFD"):
        engine(damaging("Two")).translate(titles)
    kept = workflow_translator(damaging("Two")).translate_titles(["One", "Two"])
    assert kept == ["译One", f"译{LOST}{LOST}"] and "damaged characters" in caplog.text


def test_polishing_and_revising_keep_the_translation_instead(caplog):
    model = ScriptedModel(
        answers={
            "polish.body": polish_reply(lambda text: LOST if "坏" in text else f"{text}！"),
            "review.fix": fix_reply(lambda user: f"更好{LOST}"),
        }
    )
    units = [wy.Unit("Good.", target="好"), wy.Unit("Bad.", target="坏")]
    assert [str(text) for text in engine(model).polish(units)] == ["好！", "坏"]
    assert "damaged characters" in caplog.text
    issue = wy.Issue(0, "mistranslation", "d", "s")
    assert [str(text) for text in engine(model).revise(units, [issue])] == ["好", "坏"]


def test_continued_polishing_starts_afresh_instead_of_keeping_damaged_text():
    asked = []

    def polish(messages):
        asked.append(len(messages))
        if len(messages) > 2:
            return {"polished": [LOST]}
        return {"polished": [f"{t}！" for t in numbered(messages[-1]["content"], "to polish]")]}

    model = ScriptedModel(answers={"polish.body": polish})
    draft = workflow_translator(model).draft(["Good."])
    polisher = wy.Polisher.from_config(model, Config(source_lang="en", target_lang="zh"))
    assert polisher.refine(draft, ["Good."]) == ["译Good.！"]
    assert len(asked) == 2 and asked[0] > asked[1]


def precise(replies):
    def reply(messages):
        text = next(replies)
        return json.dumps({"translations": [text]}, ensure_ascii=False)

    return ScriptedModel(answers={"translation.body": reply, "polish.body": reply})


def test_precise_translation_asks_again_and_says_so(caplog):
    model = precise(iter(["一", "二", "三", f"四{LOST}", "四"]))
    [out] = engine(model).translate([parse("Bob stayed.")], precise=True)
    assert str(out) == "四" and len(model.requests) == 5
    with pytest.raises(wy.PrecisionError, match="U\\+FFFD"):
        engine(precise(iter([*"一二三", *[LOST] * 3]))).translate(["Bob stayed."], precise=True)
    step = wy.PrecisionTranslator.from_config(
        precise(iter([*"一二三", *[f"四{LOST}"] * 3])), Config(source_lang="en", target_lang="zh")
    )
    [kept] = step.translate(["Bob stayed."])
    assert re.fullmatch(f"四{LOST}", str(kept)) and "damaged characters" in caplog.text
