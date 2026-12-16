"""Token counting, lossless balanced splitting and budget grouping with the real tokenizer."""

import pytest
from wenyi_core.text.tokens import count_tokens, group_by_budget, split_balanced_tokens


@pytest.mark.parametrize(
    ("source", "budget", "expected"),
    [
        ("", 8, []),
        (" x" * 7, 8, [7]),
        (" x" * 8, 8, [8]),
        (" x" * 9, 8, [4, 5]),
        (" x" * 16, 8, [8, 8]),
        (" x" * 17, 8, [5, 6, 6]),
        (" x" * 7, 1, [1] * 7),
        ("中" * 3 + "🙂" + "文" * 4, 8, [5, 4]),
        ("中" * 7 + "🙂" + "文" * 7, 8, [5, 5, 6]),
    ],
)
def test_balanced_split_uses_fewest_even_chunks(source, budget, expected):
    chunks = split_balanced_tokens(source, budget)
    assert "".join(chunks) == source
    assert [count_tokens(chunk) for chunk in chunks] == expected


@pytest.mark.parametrize(
    "source",
    [
        "中文段落与标点，保留原始内容。\n" * 17,
        "日本語の文章を順番どおりに保持する。\n" * 17,
        "Привет, мир! مرحبا بالعالم!\n" * 17,
        "🙂👩🏽‍💻🚀e\u0301\n" * 17,
        " \t\r\nHello 中文🙂 world!\r\n" * 17,
    ],
)
@pytest.mark.parametrize("budget", [8, 17, 32])
def test_balanced_split_preserves_unicode_and_whitespace(source, budget):
    chunks = split_balanced_tokens(source, budget)
    assert "".join(chunks) == source
    assert all(chunk and count_tokens(chunk) <= budget for chunk in chunks)


@pytest.mark.parametrize("budget", [0, -1])
def test_balanced_split_rejects_nonpositive_budget(budget):
    with pytest.raises(ValueError, match="positive"):
        split_balanced_tokens("text", budget)


def test_balanced_split_rejects_budget_smaller_than_one_codepoint():
    assert count_tokens("🙂") > 1
    with pytest.raises(ValueError, match="Unicode"):
        split_balanced_tokens("🙂", 1)


def test_control_token_spellings_are_ordinary_text():
    """A book about language models must not stop the tokenizer."""
    text = "The <|endoftext|> marker ends a document. " * 8
    assert count_tokens(text) > count_tokens("The marker ends a document. " * 8)
    chunks = split_balanced_tokens(text, 40)
    assert "".join(chunks) == text and len(chunks) > 1


def test_grouping_uses_token_counts_not_characters():
    # Under cl100k_base these are 2 + 2 + 1 tokens. A 4-token budget packs the
    # first pair together; a 4-character budget would have split after "hell".
    sources = ["hello world", "foo bar", "x"]
    assert [count_tokens(source) for source in sources] == [2, 2, 1]
    assert group_by_budget(sources, 4, size=count_tokens) == [["hello world", "foo bar"], ["x"]]


@pytest.mark.parametrize(
    ("sizes", "budget", "max_items", "expected"),
    [
        ([], 5, None, []),
        ([5], 5, None, [[0]]),  # Exactly the budget still fits.
        ([2, 3, 1], 5, None, [[0, 1], [2]]),
        ([9, 1, 1], 5, None, [[0], [1, 2]]),  # Oversized items stand alone.
        ([1, 9], 5, None, [[0], [1]]),
        ([0, 0, 0], 0, None, [[0, 1, 2]]),
        ([1, 1, 1, 1, 1], 100, 2, [[0, 1], [2, 3], [4]]),
        ([1, 4, 1], 5, 2, [[0, 1], [2]]),
    ],
)
def test_grouping_keeps_order_budget_and_item_limit(sizes, budget, max_items, expected):
    groups = group_by_budget(
        range(len(sizes)), budget, size=lambda index: sizes[index], max_items=max_items
    )
    assert groups == expected
