"""Token counting, lossless splitting, joining and budget grouping with the real tokenizer."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
import tiktoken
import wenyi_core as wy
from tiktoken.load import load_tiktoken_bpe
from tiktoken_ext import openai_public
from wenyi_core.text import tokens
from wenyi_core.text.tokens import count_tokens, group_by_budget, split_balanced_tokens

VOCABULARY = Path(tokens.__file__).parent / "vocabulary" / f"{tokens.ENCODING_NAME}.tiktoken"


def test_first_count_needs_neither_a_network_nor_a_cache(tmp_path):
    """A new process has no encoding yet, and a refused proxy exposes any download."""
    cache = tmp_path / "cache"
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
    env |= {"TIKTOKEN_CACHE_DIR": str(cache), "HTTPS_PROXY": "http://127.0.0.1:1"}
    code = "from wenyi_core.text.tokens import count_tokens; print(count_tokens('Hello 中文'))"
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60
    )
    assert (result.returncode, result.stdout.strip()) == (0, "3"), result.stderr[-2000:]
    assert not cache.exists()


def test_packaged_encoding_is_the_one_tiktoken_defines(monkeypatch):
    """Batch boundaries belong to cache identity, so nothing about the encoding may drift."""
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", "")  # Read the packaged file, not a cached copy.
    monkeypatch.setattr(
        openai_public,
        "load_tiktoken_bpe",
        lambda url, expected_hash: load_tiktoken_bpe(str(VOCABULARY), expected_hash),
    )
    expected = tiktoken.Encoding(**openai_public.ENCODING_CONSTRUCTORS[tokens.ENCODING_NAME]())
    actual = tokens._encoding()
    for name in ("name", "_pat_str", "_special_tokens", "_mergeable_ranks"):
        # Not a bare comparison: pytest would render a diff of 100,000 entries.
        same = getattr(actual, name) == getattr(expected, name)
        assert same, f"{name} differs from tiktoken's definition"


def test_concurrent_first_counts_build_one_encoding(monkeypatch):
    built = []
    build = tiktoken.Encoding
    monkeypatch.setattr(tiktoken, "Encoding", lambda *a, **k: built.append(1) or build(*a, **k))
    tokens._load_encoding.cache_clear()
    start = Barrier(4)

    def count(_):
        start.wait(timeout=10)
        return count_tokens("Hello 中文")

    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(count, range(4))) == [3] * 4
    assert len(built) == 1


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


def test_split_text_cuts_after_sentences_and_gives_the_text_back():
    text = "The keeper counted the waves. " * 20 + "\n" + "灯塔守护者数着浪花。" * 20
    parts = wy.split_text(text, 40)
    assert "".join(parts) == text and len(parts) > 2
    assert all(count_tokens(part) <= 40 for part in parts)
    assert all(part.rstrip()[-1] in ".。" for part in parts)
    assert wy.split_text("Short.", 40) == ["Short."]
    # A sentence longer than the budget is cut within itself.
    assert "".join(wy.split_text("word " * 100, 10)) == "word " * 100
    with pytest.raises(ValueError):
        wy.split_text("x", 0)


@pytest.mark.parametrize(
    ("parts", "translations", "joined"),
    [
        # The space at the edge of a part is put back.
        (["He came.", " She left."], ["Il vint.", "Elle partit."], "Il vint. Elle partit."),
        # Text without spaces became text with them.
        (["他来了。", "她走了。"], ["He came.", "She left."], "He came. She left."),
        # A line break stays a line break.
        (["He came.\n", "She left."], ["他来了。", "她走了。"], "他来了。\n她走了。"),
        # Text with spaces became text without them.
        (["He came. ", "She left."], ["他来了。", "她走了。"], "他来了。她走了。"),
        # What the model kept is not doubled, and nothing else changes.
        (["He came. ", "She left."], ["Il vint. ", "Elle partit."], "Il vint. Elle partit."),
        (["A", "B", "C"], ["a", "", "c"], "ac"),
    ],
)
def test_join_text_puts_back_the_white_space_a_model_leaves_out(parts, translations, joined):
    assert wy.join_text(parts, translations) == joined


def test_join_text_needs_a_translation_for_each_part():
    with pytest.raises(ValueError):
        wy.join_text(["a", "b"], ["x"])
