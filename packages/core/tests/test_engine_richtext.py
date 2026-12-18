"""Rich text keeps format data intact without exposing offsets or losing nesting."""

from __future__ import annotations

import html
from dataclasses import FrozenInstanceError

import pytest
from wenyi_core import OBJECT_CHAR, Placeholder, RichText, RichTextBuilder, Span, TextRun, protect
from wenyi_core.text.richtext import from_json, to_json

from tests.engine_fixtures import parse, render


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "plain",
        "{x}",
        "{x}{y}",
        "<i>all</i>",
        "a <i>b</i> c <b>d</b>",
        "<i><b>same range</b></i>",
        "<b><i>same range</i></b>",
        "<i>outer <b>inner</b></i> tail",
        "<i><b>a</b><u>b</u></i>",
        # Zero-width offsets could not tell the next four apart.
        "<i>{x}</i> hi",
        "{x}<i> hi</i>",
        "<b>hi</b>{x}",
        "<b>hi{x}</b>",
        "<i>{x}</i>{y}<b>{z}</b>",
    ],
)
def test_parsing_and_rendering_round_trips_every_nesting(raw):
    value = parse(raw)
    assert render(value) == raw
    assert from_json(to_json(value)) == value


def test_plain_text_is_one_immutable_run_unless_empty():
    assert list(RichText("").iter_runs()) == []
    [run] = RichText(" 你好🌊\n").iter_runs()
    assert run == TextRun(" 你好🌊\n", 0, 5)
    with pytest.raises(FrozenInstanceError):
        setattr(run, "start", 1)


def test_runs_follow_nested_boundaries_and_restore_the_enclosing_span():
    value = parse("a<b>b<i><u>cd</u></i><i>e</i>f</b>g")
    bold, italic, underline, sibling = value.spans
    assert list(value.iter_runs()) == [
        TextRun("a", 0, 1),
        TextRun("b", 1, 2, (bold,)),
        TextRun("cd", 2, 4, (bold, italic, underline)),
        TextRun("e", 4, 5, (bold, sibling)),
        TextRun("f", 5, 6, (bold,)),
        TextRun("g", 6, 7),
    ]


def test_object_runs_keep_the_original_items_and_count_one_character_each():
    builder = RichTextBuilder().text("A").open({"bold": True}).text("B")
    builder.placeholder("{price}").open("link").placeholder({"id": 9}, note=True).close()
    value = builder.close().placeholder("!").text("C").build()
    bold, link = value.spans
    price, note, last = value.placeholders
    runs = list(value.iter_runs())
    assert runs == [
        TextRun("A", 0, 1),
        TextRun("B", 1, 2, (bold,)),
        TextRun("", 2, 3, (bold,), price),
        TextRun("", 3, 4, (bold, link), note),
        TextRun("", 4, 5, (), last),
        TextRun("C", 5, 6),
    ]
    assert runs[3].placeholder is note and runs[3].spans[0] is bold


def test_runs_do_not_decide_what_to_do_with_unresolved_items():
    source = parse("<b>Fare</b>{price}")
    value = RichText("票价", unresolved=source.items)
    assert list(value.iter_runs()) == [TextRun("票价", 0, 2)]
    assert value.unresolved == source.items
    assert list(value.with_fallback().iter_runs()) == [
        TextRun("票价", 0, 2),
        TextRun("", 2, 3, placeholder=source.placeholders[0]),
    ]


def test_escaping_applies_to_literal_text_only():
    value = parse("a < b & <i>{x}</i>")
    assert (
        value.render(
            text=html.escape,
            placeholder=lambda data: f"<var name='{data}'/>",
            span=lambda inner, tag: f"<{tag}>{inner}</{tag}>",
        )
        == "a &lt; b &amp; <i><var name='{x}'/></i>"
    )


def test_text_form_shows_string_objects_and_hides_structured_ones():
    value = RichTextBuilder().text("a ").placeholder("{x}").placeholder({"formula": 1}).build()
    assert str(value) == "a {x}"


def test_spans_around_nothing_are_dropped():
    assert parse("a<i></i>b") == RichText("ab")


def test_protect_extracts_each_match_and_ignores_empty_ones():
    value = protect("Hi {a}{b}!", r"\{\w+\}")
    assert value.text == f"Hi {OBJECT_CHAR}{OBJECT_CHAR}!"
    assert [item.data for item in value.placeholders] == ["{a}", "{b}"]
    assert protect("abc", r"x*") == RichText("abc")


def test_fallback_keeps_objects_and_gives_up_styles():
    source = parse("<i>Hi</i> {x}")
    translated = RichText("你好", unresolved=source.items)
    assert str(translated) == "你好"
    assert render(translated.with_fallback()) == "你好{x}"
    assert translated.with_fallback().unresolved == ()


@pytest.mark.parametrize(
    "build, message",
    [
        (lambda: RichText(OBJECT_CHAR), "object characters"),
        (lambda: RichText("a", (Placeholder("x"),)), "object characters"),
        (lambda: RichText("abc", spans=(Span(1, 1),)), "empty or outside"),
        (lambda: RichText("abc", spans=(Span(0, 4),)), "empty or outside"),
        (lambda: RichText("abc", spans=(Span(0, 2), Span(1, 3))), "crosses"),
        (
            lambda: RichText("abc", spans=(Span(0, 1, key="k"), Span(1, 2, key="k"))),
            "unique",
        ),
        (lambda: RichTextBuilder().text(OBJECT_CHAR), "U\\+FFFC"),
        (lambda: RichTextBuilder().close(), "no matching open"),
        (lambda: RichTextBuilder().open("i").build(), "no matching close"),
    ],
)
def test_invalid_structure_is_rejected_when_built(build, message):
    with pytest.raises(ValueError, match=message):
        build()
