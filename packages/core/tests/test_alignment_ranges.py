"""Ranges located from the text itself: kept text, and what a short remainder leaves over."""

from __future__ import annotations

import json

import pytest
from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.steps.agents.annotation_aligner import AnnotationAligner
from wenyi_core.text.alignment import AlignmentUnit
from wenyi_core.text.alignment.ranges import range_beside, remainder, unchanged_range


def split(marked: str) -> tuple[str, int, int]:
    """Read a text whose range stands between two bars."""
    before, inside, after = marked.split("|")
    return before + inside + after, len(before), len(before) + len(inside)


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("As shown by (|Li et al., 2021).| before", "此前（|Li et al., 2021）。|已证明"),
        ("see |[12]| and [13]", "参见|［12］|和［13］"),
        ("The matrix |A| times AB", "矩阵|A|乘以 AB"),
        ("in Section |3|, not 3.2", "见第|3|节，而非 3.2 节"),
        # Surrounding letters tell repetitions apart, even in another order.
        ("Su et al., |2024|; Tan et al., 2024", "Tan et al., 2024；Su et al., |2024|"),
        # Without any, equally frequent repetitions keep their order.
        ("|w| is short and w is long", "|w| 短而 w 长"),
        ("w is short and |w| is long", "w 短而 |w| 长"),
        # A shared script needs a number or a name of several words.
        ("in |New York| today", "aujourd'hui à |New York|"),
        ("see |Fig. 3| here", "voir |Fig. 3| ici"),
    ],
)
def test_kept_text_is_found_in_the_translation(source, target):
    expected, start, end = split(target)
    assert unchanged_range(*split(source), expected) == (start, end)


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("a |red| book", "一本红色的书"),
        ("gold |or| silver", "de l'or ou de l'argent"),
        ("|I| walk with boys", "I ragazzi camminano"),
        ("version |3| of it", "它的 3.2 版"),
        ("the matri|x| x", "矩阵 x"),  # Part of a word.
        ("|w| and w and w", "w 与 w"),  # A repetition was dropped, but which?
        ("|b| is reached when Ax = b", "当 Ax = b 时，得到 b"),  # The order changed.
        ("we use |attention| here", "这里使用注意力（attention）"),  # Belongs to the term too.
        ("a red| ... |book", "红色的……书"),
    ],
)
def test_uncertain_text_is_not_guessed(source, target):
    assert unchanged_range(*split(source), target) is None


@pytest.mark.parametrize(
    ("source", "parts", "target"),
    [
        ("|All values are positive| (see Table 1).", ["见表 1"], "|所有值均为正|（见表 1）。"),
        ("|All values are positive.| See Table 1.", ["见表 1"], "|所有值均为正。|见表 1。"),
        ("Note: |all values are positive|.", ["注意"], "注意：|所有值均为正|。"),
        # The translation moves the rest to the front.
        ("|All values are positive| in Table 1.", ["在表 1 中"], "在表 1 中，|所有值均为正|。"),
        ("In 2020, |all values rose| here", ["2020 年", "这里"], "2020 年，这里|所有值都上升了|"),
        # Only punctuation is outside, so the whole translation is inside.
        ("(|Ada met Bo|).", [], "（|阿达见到了博|）。"),
        ("|What?|)", [], "|什么？|）"),
    ],
)
def test_the_remainder_leaves_the_range_over(source, parts, target):
    text, start, end = split(source)
    translated, *expected = split(target)
    located = [(translated.index(part), translated.index(part) + len(part)) for part in parts]
    outside = remainder(text, start, end)
    assert outside is not None and len(outside) == len(parts)
    assert range_beside(text, start, end, translated, located) == tuple(expected)


@pytest.mark.parametrize(
    ("source", "part", "target"),
    [
        # The rest interrupts the range, or leaves nothing.
        ("|All values are positive| in Table 1", "表 1 中", "所有表 1 中的值均为正"),
        ("|All values are positive| in Table 1", "表 1 中的正值", "表 1 中的正值"),
        # Only half of the second sentence was located.
        (
            "|All values rose.| As shown, they rose.",
            "它们都上升了",
            "所有值都上升。如图，它们都上升了。",
        ),
        ("Values rose, as shown. |All did.|", "数值上升了", "数值上升了，如图。所有值都是。"),
        # One of two quotes cannot be told from the range's own.
        ("Note “|all values are positive|”", "注意", "注意所有值均为正"),
    ],
)
def test_an_interrupted_or_empty_range_is_not_guessed(source, part, target):
    start = target.index(part)
    assert range_beside(*split(source), target, [(start, start + len(part))]) is None


def test_a_range_that_covers_less_than_half_has_no_remainder():
    assert remainder(*split("The |red| book")) is None
    assert remainder(*split("〘object:o1〙 |is| 〘object:o2〙")) == ((0, 11), (15, 26))


def align(source: str, target: str, replies: dict[str, dict]):
    """Align one range; ``replies`` maps the text in focus to the model's answer."""
    text, start, end = split(source)
    asked = []

    def handler(messages, *_):
        payload = json.loads(messages[-1]["content"].split("INPUT JSON:\n", 1)[1])
        focus = payload["source_with_focus"].split("<focus>")[1].split("</focus>")[0]
        asked.append(focus)
        return json.dumps(replies[focus])

    item = {"id": "a", "mode": "range", "source_start": start, "source_end": end}
    aligner = AnnotationAligner(
        FakeClient(handler=handler), Config.from_dict({"llm": {"preset": "fake"}})
    )
    [row] = aligner.align_unit(AlignmentUnit("u", text, target, (item,))).placements
    placed = row["status"] == "aligned" and target[row["target_start"] : row["target_end"]]
    return placed, row["method"], asked


LONG = "Every value that we measured in the first experiment is positive"
LONG_ZH = "我们在第一次实验中测得的每个值都是正的"


def test_kept_text_and_kept_remainders_need_no_request():
    assert align("see |[12]| for it", "参见 [12]", {}) == ("[12]", "unchanged_source_text", [])
    assert align("|Overview| 3", "概述 3", {}) == ("概述", "inverted_remainder", [])


def test_a_long_range_is_located_by_a_request_for_the_short_remainder():
    placed, method, asked = align(
        f"|{LONG}|, as expected.",
        f"正如预期，{LONG_ZH}。",
        {"as expected": {"target_quote": "正如预期", "context": "正如预期，我们"}},
    )
    assert (placed, method, asked) == (LONG_ZH, "inverted_remainder", ["as expected"])


@pytest.mark.parametrize(
    "reply",
    [
        {"abstain": True},
        {"target_quote": "测得的", "context": "测得的每个值"},  # Inside the range.
    ],
)
def test_an_unusable_remainder_falls_back_to_the_range_itself(reply):
    placed, method, asked = align(
        f"|{LONG}|, as expected.",
        f"{LONG_ZH}，正如预期。",
        {"as expected": reply, LONG: {"target_quote": LONG_ZH, "context": f"{LONG_ZH}，正如"}},
    )
    assert (placed, method, asked) == (LONG_ZH, "llm_source_focus", ["as expected", LONG])


def test_a_short_range_is_requested_directly():
    placed, method, asked = align(
        "The |red book|",
        "红色的书",
        {"red book": {"target_quote": "红色的书", "context": "红色的书"}},
    )
    assert (placed, method, asked) == ("红色的书", "llm_source_focus", ["red book"])
