"""Engine translation and alignment through the real prompts, without a network or pipeline."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

import pytest
from wenyi_core import (
    OBJECT_CHAR,
    Aligner,
    RichText,
    TranslationError,
    Translator,
    Unit,
    protect,
)
from wenyi_core.llm.errors import describe_provider_failure

from tests.engine_fixtures import MARKER, ScriptedModel, focused, parse, render


def variables(text: str) -> RichText:
    return protect(text, r"\{\w+\}")


def test_units_rich_text_and_strings_translate_in_order():
    model = ScriptedModel()
    out = Translator(model, "en", "zh").translate(
        [Unit("One.", {"a": 1}), RichText("Two."), "Three."], context="前文", following="Four."
    )
    assert [str(item) for item in out] == ["译One.", "译Two.", "译Three."]
    [request] = model.bodies
    assert request["items"] == ["One.", "Two.", "Three."]
    assert request["context"] == "前文"
    assert request["following"] == '"Four."'
    assert Translator(model, "en", "zh").translate([]) == []


def test_objects_travel_with_the_sentence_and_may_change_order():
    source = variables("{a} met {b} twice.")

    def reorder(text: str) -> str:
        first, second = MARKER.findall(text)
        return f"{second}被{first}遇见两次。"

    model = ScriptedModel(reorder)
    [out] = Translator(model, "en", "zh").translate([source])
    assert str(out) == "{b}被{a}遇见两次。"
    assert out.unresolved == ()
    # The model sees what each object stands for, but only as a reference.
    assert [item["source"] for item in model.bodies[0]["references"]] == ["{a}", "{b}"]
    assert "{a}" not in model.bodies[0]["items"][0]


def test_equal_objects_in_one_request_stay_with_their_own_unit():
    model = ScriptedModel(lambda text: "译" + "".join(MARKER.findall(text)))
    out = Translator(model, "en", "zh").translate([variables("a {x}"), variables("b {x}")])
    assert [str(item) for item in out] == ["译{x}", "译{x}"]
    markers = [marker for item in model.bodies[0]["items"] for marker in MARKER.findall(item)]
    assert len(set(markers)) == 2


@pytest.mark.parametrize("damage", ["", "{0}{0}", "〘object:u9.9〙"])
def test_lost_duplicated_or_invented_objects_are_reported_not_guessed(damage):
    model = ScriptedModel(lambda text: "你好" + damage.replace("{0}", MARKER.findall(text)[0]))
    [out] = Translator(model, "en", "zh").translate([variables("Hello {x}")])
    assert out.text == "你好"
    assert [item.data for item in out.unresolved] == ["{x}"]
    assert str(out.with_fallback()) == "你好{x}"


def test_object_character_invented_by_the_model_never_becomes_an_object():
    model = ScriptedModel(lambda text: f"你{OBJECT_CHAR}好" + MARKER.findall(text)[0])
    [out] = Translator(model, "en", "zh").translate([variables("Hello {x}")])
    assert str(out) == "你好{x}"


def test_text_without_words_is_returned_without_a_request():
    model = ScriptedModel()
    sources = [parse("<i>{x}</i> — 42"), RichText("♪"), RichText("")]
    assert Translator(model, "en", "zh").translate(sources) == sources
    assert model.requests == []


@pytest.mark.parametrize("text", ["Costs $5, or ${price}.", "100% {literal} $$"])
def test_custom_prompts_are_literal_text(text):
    model = ScriptedModel()
    Translator(model, "en", "zh", instructions=text).translate(["Hi."])
    Translator(model, "en", "zh", system=text).translate(["Hi."])
    added, replaced = (request["system"] for request in model.bodies)
    assert text in added and "experienced" in added
    assert replaced.startswith(text) and "experienced" not in replaced


def test_replacing_the_prompt_keeps_the_output_and_object_contracts():
    model = ScriptedModel(lambda text: text.replace("Hi", "嗨"))
    translator = Translator(
        model, "en", "zh", system="You translate games.", instructions="Be brief."
    )
    assert str(translator.translate([variables("Hi {x}")])[0]) == "嗨 {x}"
    system, user = model.bodies[0]["system"], model.bodies[0]["user"]
    assert '{"translations":' in system
    assert "Protected-object markers" in user
    assert "Protected-object markers" not in system
    assert system.index("You translate games.") < system.index("Be brief.")


def test_prompt_changes_stay_inside_their_translator():
    model = ScriptedModel()
    Translator(model, "en", "zh", system="Custom.").translate(["Hi."])
    Translator(model, "en", "zh").translate(["Hi."])
    assert "Custom." not in model.bodies[1]["system"]


def test_oversized_units_are_split_sent_in_order_and_joined():
    sentences = [f"Sentence number {index} ends here. " for index in range(12)]
    source = "".join(sentences).rstrip()
    model = ScriptedModel(lambda text: text.strip().replace("Sentence", "Satz"))
    out = Translator(model, "en", "de", max_request_tokens=20).translate(
        [source, "Short."], following="Next."
    )
    assert str(out[0]) == source.replace("Sentence", "Satz")
    assert str(out[1]) == "Short."
    assert len(model.bodies) > 2
    assert model.bodies[0]["context"] == "(none)"
    assert model.bodies[1]["context"].endswith(
        model.bodies[0]["items"][-1].strip().replace("Sentence", "Satz")
    )
    assert model.bodies[-1]["following"] == '"Next."'


def test_splitting_text_written_without_spaces_adds_none():
    model = ScriptedModel(lambda text: "译文。")
    [out] = Translator(model, "en", "zh", max_request_tokens=8).translate(
        ["One sentence is here. Another sentence is here. A third one is here."]
    )
    assert re.fullmatch(r"(译文。){2,}", str(out))


def test_objects_survive_splitting_at_every_boundary():
    source = variables("{a}First sentence is here {b}. {c}Second sentence is here.{d}")
    model = ScriptedModel(lambda text: text.replace("sentence", "Satz"))
    [out] = Translator(model, "en", "de", max_request_tokens=6).translate([source])
    assert len(model.bodies) > 1
    assert str(out) == str(source).replace("sentence", "Satz")
    assert out.unresolved == ()


def test_unusable_output_raises_one_error_and_provider_failures_pass_through():
    with pytest.raises(TranslationError, match="no usable translation"):
        Translator(ScriptedModel(lambda text: ""), "en", "zh").translate(["Hi.", "Yo."])
    with pytest.raises(ConnectionError) as caught:
        Translator(ScriptedModel(fail_on="Hi"), "en", "zh").translate(["Hi."])
    assert describe_provider_failure(caught.value)


def test_one_translator_can_be_shared_between_threads():
    model = ScriptedModel(lambda text: "译" + text)
    translator = Translator(model, "en", "zh")
    sources = [variables(f"Line {index} {{v{index}}}") for index in range(64)]
    with ThreadPoolExecutor(16) as pool:
        out = list(pool.map(lambda item: translator.translate([item])[0], sources))
    assert [str(item) for item in out] == [f"译Line {i} {{v{i}}}" for i in range(64)]


# Alignment.


def quote(target: str, context: str):
    return {"target_quote": target, "context": context}


def test_spans_follow_their_words_and_keep_nesting():
    source = parse("I read <i>The <b>Old</b> House</i> twice.")
    target = RichText("《老房子》我读了两遍。", unresolved=source.spans)
    answers = {"The Old House": quote("老房子", "《老房子》"), "Old": quote("老", "老房子")}
    model = ScriptedModel(locate=lambda p: answers[focused(p)])
    [out] = Aligner(model, "en", "zh").align([source], [target])
    assert render(out) == "《<i><b>老</b>房子</i>》我读了两遍。"
    assert out.unresolved == ()


def test_translate_then_align_is_the_complete_rich_text_path():
    source = parse("<i>{who}</i> said <b>hello {name}</b>.")

    def translate(text: str) -> str:
        who, name = MARKER.findall(text)
        return f"{who}说了你好{name}。"

    def locate(payload: dict) -> dict:
        # Objects appear as the same readable token on both sides.
        [token] = [t for t in MARKER.findall(payload["immutable_target"]) if "o1" in t]
        assert f"<focus>hello {token}</focus>" in payload["source_with_focus"]
        return quote(f"你好{token}", f"说了你好{token}")

    model = ScriptedModel(translate, locate)
    out = Translator(model, "en", "zh").translate([source])
    assert [item.data for item in out[0].unresolved] == ["i", "b"]
    [aligned] = Aligner(model, "en", "zh").align([source], out)
    assert render(aligned) == "<i>{who}</i>说了<b>你好{name}</b>。"
    # The span around an object alone needed no request.
    assert len(model.requests) == 2


def test_whole_text_and_settled_translations_cost_nothing():
    model = ScriptedModel(locate=lambda payload: pytest.fail("No request expected"))
    source = parse("<i>All of it.</i>")
    aligner = Aligner(model, "en", "zh")
    [out] = aligner.align([source], [RichText("全部。", unresolved=source.spans)])
    assert render(out) == "<i>全部。</i>"
    assert aligner.align([source], [out]) == [out]
    assert aligner.align([], []) == []


@pytest.mark.parametrize(
    ("raw", "expected", "left"),
    [
        ("<i>All of it.</i>", "<i>全部。</i>", []),
        (" <i><b>All of it.</b></i>\n", "<i><b>全部。</b></i>", []),
        ("<i>All <b>of</b> it.</i>", "<i>全部。</i>", ["b"]),  # The inner one has to be located.
        ("<i>All of it</i>.", "全部。", ["i"]),
        ("<i>All</i> <b>of it.</b>", "全部。", ["i", "b"]),
        ("<i>All of it.</i>{x}", "全部。", ["{x}", "i"]),
    ],
)
def test_a_span_around_the_whole_text_is_inherited_without_alignment(raw, expected, left):
    source = parse(raw)
    unit = Unit(source, target="全部。")  # Also for a translation from somewhere else.
    assert render(unit.output) == expected
    assert [item.data for item in unit.output.unresolved] == left


def test_translate_returns_whole_spans_in_place():
    model = ScriptedModel(lambda text: "译" + text)
    out = Translator(model, "en", "zh").translate(
        [parse("<i>Let {x} be.</i>"), parse("<i>Let</i> {x} be.")]
    )
    assert render(out[0]) == "<i>译Let {x} be.</i>" and not out[0].unresolved
    assert [item.data for item in out[1].unresolved] == ["i"]


@pytest.mark.parametrize("edge", ["start", "end"])
def test_an_object_put_back_at_the_edge_stays_inside_the_whole_span(edge):
    source = parse("<i>{x} grows</i>" if edge == "start" else "<i>grows {x}</i>")

    def locate(payload: dict) -> dict:
        [marker] = payload["markers"]
        return {
            "id": payload["id"],
            "search": "增长",
            "replacement": f"{marker}增长" if edge == "start" else f"增长{marker}",
        }

    [out] = Aligner(ScriptedModel(locate=locate), "en", "zh").align([source], ["增长"])
    assert render(out) == ("<i>{x}增长</i>" if edge == "start" else "<i>增长{x}</i>")
    assert out.unresolved == ()


def test_lost_object_is_put_back_beside_the_ones_that_survived():
    source = variables("Hello {a}, you owe {b} coins.")

    def drop_first(text: str) -> str:
        return f"你好，你欠{MARKER.findall(text)[1]}枚硬币。"

    def locate(payload: dict) -> dict:
        assert payload["object_reference"]["source"] == "{a}"
        assert payload["immutable_target"] == "你好，你欠枚硬币。"
        return {
            "id": payload["id"],
            "search": "你好",
            "replacement": "你好" + payload["markers"][0],
        }

    model = ScriptedModel(drop_first, locate)
    out = Translator(model, "en", "zh").translate([source])
    [aligned] = Aligner(model, "en", "zh").align([source], out)
    assert str(aligned) == "你好{a}，你欠{b}枚硬币。"
    assert [item.data for item in aligned.placeholders] == ["{a}", "{b}"]


@pytest.mark.parametrize(
    "answer",
    [
        {"abstain": True},
        {"target_quote": "没有", "context": "没有"},
        {"target_quote": "object", "context": "〘object:o0〙"},  # Cuts through an object token.
        {},
    ],
)
def test_unreliable_answers_leave_the_item_unresolved(answer, caplog):
    source = parse("A <i>small</i> {x}.")
    target = RichText(f"一个小{OBJECT_CHAR}。", source.placeholders, unresolved=source.spans)
    model = ScriptedModel(locate=lambda payload: answer)
    [out] = Aligner(model, "en", "zh").align([source], [target])
    assert out == target
    assert "stay unresolved" in caplog.text


def test_crossing_spans_keep_the_outer_one():
    source = parse("<i>red <b>book</b></i> shop")
    target = RichText("红书店", unresolved=source.spans)
    answers = {"red book": quote("红书", "红书店"), "book": quote("书店", "红书店")}
    model = ScriptedModel(locate=lambda p: answers[focused(p)])
    [out] = Aligner(model, "en", "zh").align([source], [target])
    assert render(out) == "<i>红书</i>店"
    assert [item.data for item in out.unresolved] == ["b"]


def test_align_accepts_hand_written_strings_and_rejects_a_count_mismatch():
    model = ScriptedModel()
    source = parse("<i>Hi</i> there")
    [out] = Aligner(model, "en", "zh").align([Unit(source)], ["你好"])
    assert out.unresolved == source.spans
    with pytest.raises(ValueError):
        Aligner(model, "en", "zh").align([source], [])
