"""Offline tests for previewing and executing body translation requests."""

from __future__ import annotations

from copy import deepcopy

import pytest
from wenyi_core.agents.translator import AlignmentError, Translator
from wenyi_core.alignment.objects import object_marker
from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.glossary import GlossaryTerm


def _translator(handler=None, *, note_workers=0):
    config = Config.from_dict(
        {
            "language": {"source": "en", "target": "zh"},
            "llm": {"preset": "fake"},
            "pipeline": {"align_retry_limit": 1, "glossary_note_workers": note_workers},
        }
    )
    client = FakeClient(handler)
    return Translator(client, config), client


@pytest.mark.parametrize(("source", "eligible"), [("中文", True), ("  ", False), ("3.14%", False)])
def test_needs_translation_preserves_unicode_letter_predicate(source, eligible):
    assert Translator.needs_translation(source) is eligible
    assert Translator._needs_translation(source) is eligible


@pytest.mark.parametrize(
    ("sources", "indices", "reference"),
    [
        (["—", "First", "42", "末段", "-", "10"], [1, 3], "-"),
        (["—", "First", "末段"], [1, 2], "Outside"),
        (["—", "42"], [], "Outside"),
        ([], [], "Outside"),
    ],
)
def test_batch_positions_returns_filtered_indices_and_immediate_source_neighbor(
    sources, indices, reference
):
    assert Translator.batch_positions(sources, next_source="Outside") == (indices, reference)


def test_preview_matches_book_request_with_filtered_context_and_protected_objects():
    translator, client = _translator(lambda *_: '{"translations":["正文"]}')
    source = "May saw this."
    marker = object_marker("figure-1", source)
    annotation_contexts = [
        [
            {
                "target_key": "figure-1",
                "source": "Example figure",
                "marker": marker,
                "source_offset": "4",
            }
        ]
    ]
    inputs = {
        "glossary_terms": [GlossaryTerm("May", "梅")],
        "style": "Use short sentences.",
        "context": "Recent translation.",
        "book_synopsis": "Whole book.",
        "chapter_digest": "This chapter.",
    }
    preview = translator.batch_messages(
        [source], annotation_contexts=annotation_contexts, next_source="42", **inputs
    )
    assert client.calls == []
    assert translator.last_batch_turn is None
    assert translator.last_batch_indices is None

    assert translator.translate_batch(
        [source, "42"],
        annotation_contexts=[
            *annotation_contexts,
            [{"target_key": "omitted", "source": "Filtered annotation"}],
        ],
        next_source="Outside the batch.",
        **inputs,
    ) == ["正文", "42"]
    assert client.calls[0]["messages"] == preview
    assert translator.last_batch_indices == [0]

    user = preview[-1]["content"]
    for content in (
        "Use short sentences.",
        "Recent translation.",
        "Whole book.",
        "This chapter.",
        "May → 梅",
        "Example figure",
        f"[0] May {marker}saw this.",
        '"42"',
    ):
        assert content in user
    assert "Filtered annotation" not in user
    assert "Outside the batch." not in user
    preview[0]["content"] = "Changed outside the agent."
    saved_turn = translator.last_batch_turn
    assert saved_turn is not None and preview[0] != saved_turn[0]
    translator.batch_messages([source], glossary_terms=[])
    assert translator.last_batch_turn is saved_turn
    assert len(client.calls) == 1


def test_frozen_first_request_keeps_normal_note_evidence_without_mutating_messages():
    request_refs = []
    note_read = '{"read_note":{"term":"May","section":"rationale"}}'

    def handler(messages, operation, json_mode):
        request_refs.append(messages)
        if len(request_refs) == 1:
            return note_read
        return '{"translations":["梅来了。"]}'

    translator, client = _translator(handler, note_workers=1)
    terms = [
        GlossaryTerm(
            "May",
            "梅",
            note="[guidance c0:s1:0-5] Keep the mapped name.\n"
            "[rationale c0:s2:0-5] May is a person.",
        )
    ]
    sources = ["May arrives."]
    preview = translator.batch_messages(sources, glossary_terms=terms, style="Frozen style.")
    original = deepcopy(preview)
    lookup = translator.render("glossary_note_lookup")
    single_request = translator.batch_messages(
        sources, glossary_terms=terms, style="Frozen style.", include_note_lookup=False
    )
    assert preview[0] == single_request[0]
    assert preview[1]["content"] == single_request[1]["content"] + "\n" + lookup
    assert "Keep the mapped name." in preview[-1]["content"]
    assert "May is a person." not in preview[-1]["content"]

    assert translator.translate_batch(
        sources, glossary_terms=terms, style="Later style.", initial_messages=preview
    ) == ["梅来了。"]
    first, followup = client.calls
    assert first["messages"] == request_refs[0] == original
    assert followup["messages"][:2] == original
    assert followup["messages"][2] == {"role": "assistant", "content": note_read}
    assert "May is a person." in followup["messages"][3]["content"]
    assert translator.last_batch_turn is not None
    assert translator.last_batch_turn[:-1] == followup["messages"]
    translator.last_batch_turn[0]["content"] = "Changed by a transcript reader."
    assert preview == original


def test_frozen_first_request_is_not_reused_on_alignment_retry_or_paragraph_fallback():
    replies = iter(['{"translations":[]}', '{"translations":[]}', '["首段"]', '["末段"]'])
    translator, client = _translator(lambda *_: next(replies))
    model_sources = ["First paragraph.", "Last paragraph."]
    preview = translator.batch_messages(
        model_sources, glossary_terms=[], style="Frozen style.", next_source="—"
    )
    targets = translator.translate_batch(
        [model_sources[0], "42", model_sources[1], "—"],
        next_source="Outside the batch.",
        style="Native style.",
        initial_messages=preview,
    )
    assert targets == ["首段", "42", "末段", "—"]
    assert [call["messages"] for call in client.calls] == [
        preview,
        translator.batch_messages(
            model_sources, glossary_terms=[], style="Native style.", next_source="—"
        ),
        translator.batch_messages(
            model_sources[:1], glossary_terms=[], style="Native style.", next_source="42"
        ),
        translator.batch_messages(
            model_sources[1:], glossary_terms=[], style="Native style.", next_source="—"
        ),
    ]
    assert translator.last_batch_turn is None
    assert translator.last_batch_indices is None


def test_frozen_first_request_is_unused_for_nonlinguistic_sources():
    translator, client = _translator()
    assert translator.translate_batch(
        ["—", "42"], initial_messages=[{"role": "user", "content": "Unused"}]
    ) == ["—", "42"]
    assert translator.translate_messages([], n=0) == []
    with pytest.raises(ValueError, match="nonnegative"):
        translator.translate_messages([], n=-1)
    assert client.calls == []


@pytest.mark.parametrize("response", ['{"translations":["译"]}', '["译"]'])
def test_caller_owned_request_uses_body_route_and_exactly_the_supplied_messages(response):
    def handler(messages, operation, json_mode):
        messages[0]["content"] = "Changed by the client."
        return response

    translator, client = _translator(handler, note_workers=1)
    messages = [
        {"role": "system", "content": "Translate for a chemistry journal."},
        {"role": "user", "content": "Earlier request"},
        {"role": "assistant", "content": "Earlier response"},
        {"role": "user", "content": "Translate one paragraph."},
    ]
    original = deepcopy(messages)

    assert translator.translate_messages(messages, n=1) == ["译"]
    assert messages == original
    (call,) = client.calls
    assert call["messages"] == original
    assert call["operation"] == "translation.body"
    assert call["json_mode"] is True
    assert translator.last_batch_turn is None
    assert translator.last_batch_indices is None


@pytest.mark.parametrize(
    ("response", "error"),
    [
        ("not JSON", "Cannot parse"),
        ('{"translations":"译"}', "translation array"),
        ('{"translations":[]}', "count mismatch"),
        ('{"translations":[null]}', "non-string"),
        ('{"translations":["  "]}', "empty"),
        ('{"read_note":{"term":"May","section":"rationale"}}', "translation array"),
    ],
)
def test_caller_owned_request_rejects_invalid_output_without_recovery(response, error):
    translator, client = _translator(lambda *_: response, note_workers=1)
    messages = [{"role": "user", "content": "My translation request."}]

    with pytest.raises(AlignmentError, match=error):
        translator.translate_messages(messages, n=1)

    assert len(client.calls) == 1
    assert client.calls[0]["messages"] == messages
