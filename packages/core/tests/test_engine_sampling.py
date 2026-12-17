"""``sample_text`` reads running text from across a work, never only its first pages."""

from __future__ import annotations

import re

import pytest
import wenyi_core as wy
from wenyi_core.text.tokens import count_tokens

LABEL = re.compile(r"^【[^】]*】\n?", re.M)


def book(parts: int = 3, paragraphs: int = 30, words: int = 30) -> list[wy.Unit]:
    """Each part is a group: a title, then paragraphs that name their part and position."""
    units = []
    for part in range(parts):
        group = f"chapter {part}"
        units.append(wy.Unit(f"Part {part}", group=group, role="title"))
        for index in range(paragraphs):
            text = " ".join([f"p{part}x{index}"] * words) + "."
            units.append(wy.Unit(text, group=group))
    return units


def passages(sample: str) -> list[str]:
    return [LABEL.sub("", passage) for passage in sample.split("\n\n")]


def test_a_body_that_fits_is_returned_whole_without_titles_notes_or_labels():
    units = [
        wy.Unit("One", group="1", role="title"),
        wy.Unit("First.", group="1"),
        wy.Unit("A note.", group="1", role="note"),
        wy.Unit("Second.", group="1"),
    ]
    assert wy.sample_text(units) == "First.\nSecond."
    assert wy.sample_text(["First.", "Second."]) == "First.\nSecond."


def test_passages_come_from_evenly_spread_points_of_the_body():
    sample = wy.sample_text(book(), 1000)
    labels = re.findall(r"【[^】]*】", sample)
    assert labels == [
        "【Sample at about 10% of the text, under “Part 0”】",
        "【Sample at about 30% of the text, under “Part 0”】",
        "【Sample at about 50% of the text, under “Part 1”】",
        "【Sample at about 70% of the text, under “Part 2”】",
        "【Sample at about 90% of the text, under “Part 2”】",
    ]
    # Each passage starts at its point: 10% of 90 paragraphs of about one size is the ninth.
    starts = [passage.split()[0] for passage in passages(sample)]
    found = [30 * int(word[1]) + int(word.split("x")[1]) for word in starts]
    assert all(abs(at - share) <= 1 for at, share in zip(found, (9, 27, 45, 63, 81)))
    assert "Part 1" not in LABEL.sub("", sample)


def test_the_body_is_never_more_than_the_budget():
    for tokens in (300, 1000, 2500, 6000):
        for windows in (1, 3, 5):
            sample = wy.sample_text(book(), tokens, windows=windows, labeled=False)
            assert count_tokens(sample.replace("\n", "")) <= tokens


def test_a_passage_stays_within_its_group():
    units = book(parts=2, paragraphs=3)
    sample = wy.sample_text(units, 200, windows=2, labeled=False)
    for passage in passages(sample):
        assert len({word[:2] for word in passage.split()}) == 1


def words(tokens: int, word: str = "word.") -> str:
    return " ".join([word] * (tokens // 2))


def test_a_passage_cuts_a_paragraph_only_at_a_sentence_and_only_when_short():
    long = " ".join(f"Sentence {i} is here." for i in range(400))
    units = [wy.Unit(long, group="1"), wy.Unit("Next paragraph.", group="1")]
    [passage] = passages(wy.sample_text(units, 200, windows=1))
    assert passage.endswith(".") and long.startswith(passage) and count_tokens(passage) <= 200
    # The middle of the body is in the second paragraph. Half a passage stops before the third,
    # which does not fit; less than half takes the start of it.
    for second, enough in ((120, True), (50, False)):
        texts = [words(400 - second, "before."), words(second, "middle."), words(320, "after.")]
        units = [wy.Unit(text, group="1") for text in texts]
        [passage] = passages(wy.sample_text(units, 200, windows=1))
        assert passage.startswith(texts[1])
        assert ("after." in passage) is not enough
        assert count_tokens(passage.replace("\n", " ")) <= 200


def test_passages_that_would_overlap_are_taken_once():
    units = [wy.Unit("Sentence. " * 1000, group="1")] + [wy.Unit("Tail.", group="1")]
    sample = wy.sample_text(units, 1000, windows=5)
    assert sample.count("【") == 1


def test_titles_count_when_there_is_no_body_and_objects_show_only_their_text():
    titles = [wy.Unit(f"Heading {i}", role="title") for i in range(3)]
    assert wy.sample_text(titles) == "Heading 0\nHeading 1\nHeading 2"
    picture = wy.RichText(f"A {wy.OBJECT_CHAR} picture.", (wy.Placeholder({"kind": "image"}),))
    formula = wy.RichText(f"Let {wy.OBJECT_CHAR} hold.", (wy.Placeholder("x > 0"),))
    assert wy.sample_text([picture, formula]) == "A  picture.\nLet x > 0 hold."
    assert wy.sample_text([]) == ""


def test_a_long_title_is_shortened_in_a_label():
    units = [wy.Unit("T" * 200, group="1", role="title")]
    units += [wy.Unit("Word. " * 300, group="1") for _ in range(3)]
    [label] = re.findall(r"【[^】]*】", wy.sample_text(units, 600, windows=1))
    assert label.endswith("…”】") and len(label) < 140


@pytest.mark.parametrize("arguments", [{"tokens": 0}, {"windows": 0}])
def test_a_budget_and_a_number_of_passages_must_be_positive(arguments):
    with pytest.raises(ValueError):
        wy.sample_text(book(), **arguments)


def test_a_single_text_is_refused():
    with pytest.raises(TypeError):
        wy.sample_text("One text")
