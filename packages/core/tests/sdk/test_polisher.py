"""Offline contracts for standalone polishing and prepared messages."""

import json

import pytest
from wenyi_core.agents.polisher import Polisher
from wenyi_core.config import Config
from wenyi_core.i18n.resources import read_text
from wenyi_core.llm.json_parser import JsonParseError
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.glossary import GlossaryTerm


def test_pair_messages_preview_matches_polish_pairs():
    config = Config(source_lang="en", target_lang="zh")
    config.pipeline.glossary_note_workers = 1
    client = FakeClient(lambda *_: '{"polished":["定稿一〘object:1〙","定稿二"]}')
    polisher = Polisher(client, config)
    sources = ["Alice speaks.", "Silence follows."]
    targets = ["艾丽丝开口。〘object:1〙", "随后一片寂静。"]
    terms = [
        GlossaryTerm("Alice", "艾丽丝", note="Use a formal register."),
        GlossaryTerm("Bob", "鲍勃", note="Unrelated private note."),
    ]

    messages = polisher.pair_messages(sources, targets, glossary_terms=terms, style="Terse prose")

    assert not client.calls
    system, user = messages
    assert [system["role"], user["role"]] == ["system", "user"]
    assert read_text("shared/protected_objects.txt").strip() in system["content"]
    assert (
        "[0] Source: Alice speaks.\n    Translation: 艾丽丝开口。〘object:1〙\n"
        "[1] Source: Silence follows.\n    Translation: 随后一片寂静。"
    ) in user["content"]
    assert "Alice → 艾丽丝" in user["content"]
    assert "Terse prose" in user["content"]
    assert terms[0].note in user["content"] and terms[1].note not in user["content"]

    assert polisher.polish_pairs(sources, targets, glossary_terms=terms, style="Terse prose") == [
        "定稿一〘object:1〙",
        "定稿二",
    ]
    [call] = client.calls
    assert call["messages"] == messages


@pytest.mark.parametrize(
    "reply",
    ['{"polished":["  定稿一","定稿二\\n"]}', '["  定稿一","定稿二\\n"]'],
)
def test_polish_messages_sends_only_supplied_messages(reply):
    client = FakeClient(lambda *_: reply)
    polisher = Polisher(client, Config(source_lang="en"))
    messages = [
        {"role": "user", "content": "  My own first turn.\n"},
        {"role": "assistant", "content": "An earlier reply."},
        {"role": "user", "content": "My own edit instructions."},
    ]
    expected = [dict(message) for message in messages]

    assert polisher.polish_messages(messages, n=2) == ["  定稿一", "定稿二\n"]
    [call] = client.calls
    assert call["messages"] == messages == expected
    assert call["operation"] == "polish.body"
    assert call["json_mode"] is True


def test_no_model_call_for_invalid_pair_lengths_or_zero_work():
    client = FakeClient()
    polisher = Polisher(client, Config(source_lang="en"))

    for pair_method in (polisher.pair_messages, polisher.polish_pairs):
        with pytest.raises(ValueError, match="a draft for each source paragraph"):
            pair_method(["Text"], [])
        assert pair_method([], []) == []
    with pytest.raises(ValueError, match="nonnegative"):
        polisher.polish_messages([], n=-1)
    assert polisher.polish_messages([{"role": "user", "content": "Unused"}], n=0) == []
    assert not client.calls


@pytest.mark.parametrize(
    "payload",
    [
        {"translations": ["one", "two"]},
        {"polished": "not a list"},
        {"polished": ["one"]},
        {"polished": ["one", "two", "extra"]},
        {"polished": ["one", None]},
        {"polished": ["one", 2]},
        {"polished": ["one", False]},
        {"polished": ["one", " \n\t"]},
    ],
)
def test_polish_messages_rejects_invalid_output(payload):
    client = FakeClient(lambda *_: json.dumps(payload))
    polisher = Polisher(client, Config(source_lang="en"))
    messages = [{"role": "user", "content": "Polish two drafts."}]

    with pytest.raises(ValueError, match="one nonblank string per input draft"):
        polisher.polish_messages(messages, n=2)

    assert len(client.calls) == 1


def test_polish_messages_propagates_parse_failure():
    client = FakeClient(lambda *_: "not JSON")
    polisher = Polisher(client, Config(source_lang="en"))

    with pytest.raises(JsonParseError):
        polisher.polish_messages([{"role": "user", "content": "Polish a draft."}], n=1)

    assert len(client.calls) == 1


def test_polish_messages_propagates_provider_failure():
    def unavailable(*_):
        raise RuntimeError("provider unavailable")

    client = FakeClient(unavailable)
    polisher = Polisher(client, Config(source_lang="en"))

    with pytest.raises(RuntimeError, match="provider unavailable"):
        polisher.polish_messages([{"role": "user", "content": "Polish a draft."}], n=1)

    assert len(client.calls) == 1
