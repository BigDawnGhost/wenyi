"""Public prompt customization for standalone text steps, with an offline client."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from typing import NamedTuple

import pytest
from wenyi_core.sdk.languages import LanguagePolicy
from wenyi_core.sdk.steps import Passage, apply_step
from wenyi_core.sdk.steps.models import PromptInput, polish_step, translate_step


class _Route(NamedTuple):
    factory: Callable
    operation: str
    result_key: str
    draft: str | None
    response_error: type[Exception]


@pytest.fixture(params=["translation.body", "polish.body"], ids=["translate", "polish"])
def route(request):
    from wenyi_core.agents.translator import AlignmentError

    if request.param == "translation.body":
        return _Route(translate_step, request.param, "translations", None, AlignmentError)
    return _Route(polish_step, request.param, "polished", "已有草稿", ValueError)


@pytest.fixture
def config():
    from wenyi_core.config import Config

    return Config(source_lang="en", target_lang="zh")


@pytest.fixture
def fake_client():
    from wenyi_core.llm.providers.fake import FakeClient

    return FakeClient


def test_custom_prompt_is_the_exact_prepared_request(route, config, fake_client):
    from wenyi_core.models.glossary import GlossaryTerm

    first = Passage("first", "The watch station.", route.draft)
    last = Passage("last", "The tide turned.", route.draft)
    number = Passage("number", "123.45")
    batch = (
        first,
        Passage("blank", "Intentionally omitted.", ""),
        Passage("saved", "Already translated.", "已完成"),
        number,
        last,
        Passage("private", "An unrelated source.", "未选中的草稿"),
    )
    only = ["last", "blank", "first"]
    new_targets = {"first": "值班站。", "last": "潮水转向了。"}
    kwargs = {}
    if route.operation == "translation.body":
        only.extend(["number", "saved"])
        new_targets["number"] = number.source
        kwargs["context"] = "Previous text about the harbor."

    requests = []

    def prompt(request: PromptInput) -> list[dict[str, str]]:
        requests.append(request)
        return [
            {"role": "system", "content": f"House request {len(requests)}"},
            {
                "role": "user",
                "content": json.dumps([p.id for p in request.passages]),
            },
        ]

    response = json.dumps({route.result_key: ["值班站。", "潮水转向了。"]})
    client = fake_client(lambda *_: response)
    glossary = [GlossaryTerm("watch station", "值班站")]
    step = route.factory(
        config, client=client, glossary_terms=glossary, style="Terse", prompt=prompt, **kwargs
    )
    glossary[0].target = "Changed after binding"
    prepared = step.prepare(batch, only=only)
    expected_messages = [
        {"role": "system", "content": "House request 1"},
        {"role": "user", "content": '["first", "last"]'},
    ]
    preview = prepared.messages
    assert preview == expected_messages
    assert client.calls == []
    (request,) = requests
    assert isinstance(request, PromptInput)
    assert request.passages == (first, last)
    assert request.operation == route.operation
    assert (request.source_lang, request.target_lang) == ("en", "zh")
    assert request.style == "Terse"
    assert request.context == kwargs.get("context", "")
    assert [(t.source, t.target) for t in request.glossary_terms] == [("watch station", "值班站")]
    assert (request.policy.context.source, request.policy.context.target) == ("en", "zh")

    preview[0]["content"] = "Caller edited the preview"
    preview.append({"role": "user", "content": "Caller added a message"})
    expected_batch = tuple(replace(p, target=new_targets.get(p.id, p.target)) for p in batch)
    assert prepared.run() == expected_batch
    assert requests == [request]
    assert [call["operation"] for call in client.calls] == [route.operation]
    assert client.calls[0]["messages"] == expected_messages

    assert apply_step(batch, step, only=only) == expected_batch
    assert len(requests) == len(client.calls) == 2
    assert client.calls[1]["messages"] == [
        {"role": "system", "content": "House request 2"},
        expected_messages[1],
    ]


@pytest.mark.parametrize(
    "messages",
    [
        pytest.param([], id="empty"),
        pytest.param({"role": "user", "content": "Not a list"}, id="not-a-list"),
        pytest.param([{"role": "user"}], id="missing-content"),
        pytest.param(
            [{"role": "system", "content": "Valid first message"}, {"role": "user", "content": 9}],
            id="non-string-content",
        ),
    ],
)
def test_malformed_prompt_messages_fail_during_prepare(route, config, fake_client, messages):
    client = fake_client()
    step = route.factory(config, client=client, prompt=lambda _: messages)

    with pytest.raises(ValueError):
        step.prepare((Passage("a", "May arrived.", route.draft),))
    assert client.calls == []


def _unexpected_prompt(_):
    pytest.fail("No model-bound passages should reach the prompt callback")


@pytest.mark.parametrize("invalid_selection", ["unknown-id", "duplicate-id"])
def test_invalid_selection_fails_before_prompt_or_provider(
    route, config, fake_client, invalid_selection
):
    client = fake_client()
    step = route.factory(config, client=client, prompt=_unexpected_prompt)
    batch = (Passage("keep", "Translate or polish this.", route.draft),)
    only = ["keep", "missing"]
    if invalid_selection == "duplicate-id":
        extra = Passage("extra", "Not selected.", route.draft)
        batch += (extra, extra)
        only = ["keep"]

    with pytest.raises(ValueError):
        step.prepare(batch, only=only)
    assert client.calls == []


def test_polish_rejects_a_selected_missing_draft_before_prompt_or_provider(config, fake_client):
    client = fake_client()
    step = polish_step(config, client=client, prompt=_unexpected_prompt)
    batch = (Passage("draft", "First.", "初稿"), Passage("pending", "Second."))

    with pytest.raises(ValueError):
        step.prepare(batch)
    assert client.calls == []


def test_no_model_work_has_empty_preview_and_preserves_passthrough(route, config, fake_client):
    client = fake_client()
    step = route.factory(config, client=client, prompt=_unexpected_prompt)
    unselected = (Passage("work", "Not selected.", route.draft),)
    blank = Passage("blank", "Intentionally omitted.", "")
    if route.operation == "translation.body":
        batch = (blank, Passage("saved", "Already translated.", "已完成"), Passage("number", "123"))
        expected = batch[:-1] + (Passage("number", "123", "123"),)
    else:
        batch = (blank, Passage("spaces", "A whitespace draft.", " \t"))
        expected = batch

    skipped = step.prepare(unselected, only=[])
    assert skipped.messages == []
    assert skipped.run() == unselected
    passthrough = step.prepare(batch)
    assert passthrough.messages == []
    assert passthrough.run() == expected
    assert client.calls == []


@pytest.mark.parametrize(
    "invalid",
    [
        pytest.param([], id="too-few"),
        pytest.param(["one", "extra"], id="too-many"),
        pytest.param([9], id="non-string"),
        pytest.param([" \t"], id="blank"),
        pytest.param({"read_note": {"term": "May", "section": "rationale"}}, id="read-note"),
    ],
)
def test_custom_response_failure_does_not_retry_or_switch_prompts(
    route, config, fake_client, invalid
):
    from wenyi_core.models.glossary import GlossaryTerm

    config.pipeline.glossary_note_workers = 1
    terms = [GlossaryTerm("May", "梅", note="Editor\n[rationale c0:s0:0-3] Background")]
    invalid_reply = invalid if isinstance(invalid, dict) else {route.result_key: invalid}
    replies = iter([json.dumps(invalid_reply), json.dumps({route.result_key: ["梅到了。"]})])
    client = fake_client(lambda *_: next(replies))
    messages = [{"role": "user", "content": "Edited arrival text; return one JSON result."}]
    step = route.factory(config, client=client, glossary_terms=terms, prompt=lambda _: messages)
    passage = Passage("a", "May arrived.", route.draft)
    prepared = step.prepare((passage,))
    assert client.calls == []

    with pytest.raises(route.response_error):
        prepared.run()
    assert [call["operation"] for call in client.calls] == [route.operation]
    assert client.calls[0]["messages"] == messages
    assert passage.target == route.draft


@pytest.mark.parametrize("use_callable", [False, True], ids=["value", "callable"])
def test_language_policy_customizes_only_the_bound_step(config, fake_client, use_callable):
    markers = {
        "source_guidance": "Read source verbs as watchkeeper commands.",
        "target_guidance": "Use concise harbor notices.",
        "pair_guidance": "Keep the harbor code names in English.",
        "punctuation": "Render a semicolon as a marked pause.",
    }
    policy = LanguagePolicy(**markers)
    with pytest.raises(AttributeError):
        setattr(policy, "target_guidance", "Changed")

    contexts = []

    def resolve(context):
        contexts.append(context)
        return policy

    batch = (Passage("a", "The tide turned."),)
    client = fake_client(lambda *_: '{"translations":["潮水转向了。"]}')
    standard = translate_step(config, client=client)
    before = standard.prepare(batch).messages
    custom = translate_step(config, client=client, policy=resolve if use_callable else policy)
    prepared = custom.prepare(batch)
    preview = prepared.messages
    customized_text = "\n".join(message["content"] for message in preview)
    assert all(marker in customized_text for marker in markers.values())
    assert all(marker not in str(before) for marker in markers.values())
    assert client.calls == []

    assert prepared.run() == (Passage("a", "The tide turned.", "潮水转向了。"),)
    assert client.calls[0]["messages"] == preview
    if use_callable:
        assert contexts
        assert all((context.source, context.target) == ("en", "zh") for context in contexts)
    assert standard.prepare(batch).messages == before
    assert translate_step(config, client=client).prepare(batch).messages == before


def test_default_preview_matches_the_first_provider_request(route, config, fake_client):
    response = json.dumps({route.result_key: ["同一段。"]})
    client = fake_client(lambda *_: response)
    step = route.factory(config, client=client)
    batch = (Passage("keep", "Visible source.", route.draft), Passage("skip", "Private source."))

    prepared = step.prepare(batch, only="keep")
    messages = prepared.messages
    assert isinstance(messages, list)
    assert any("Visible source." in message["content"] for message in messages)
    assert all("Private source." not in message["content"] for message in messages)
    assert client.calls == []

    assert prepared.run() == (Passage("keep", "Visible source.", "同一段。"), batch[1])
    assert client.calls[0]["operation"] == route.operation
    assert client.calls[0]["messages"] == messages


def test_custom_builder_can_consume_effective_rules_without_official_messages(
    route, config, fake_client
):
    def build(request: PromptInput) -> list[dict[str, str]]:
        assert "House pair rule." in request.language_guidance
        assert request.punctuation == "House punctuation."
        return [{"role": "user", "content": request.punctuation}]

    policy = LanguagePolicy(pair_guidance="House pair rule.", punctuation="House punctuation.")
    client = fake_client(lambda *_: json.dumps({route.result_key: ["有效"]}))
    prepared = route.factory(config, client=client, policy=policy, prompt=build).prepare(
        (Passage("a", "Text", route.draft),)
    )
    assert prepared.run()[0].target == "有效"
    assert client.calls[0]["messages"] == [{"role": "user", "content": "House punctuation."}]


def test_adapting_official_wording_does_not_offer_a_hidden_second_turn(config, fake_client):
    from wenyi_core.models.glossary import GlossaryTerm

    config.pipeline.glossary_note_workers = 1
    batch = (Passage("a", "May arrived."),)
    terms = [GlossaryTerm("May", "梅", note="Editor\n[rationale c0:s0:0-3] Background")]
    client = fake_client(lambda *_: '{"translations":["梅到了。"]}')
    official = translate_step(config, client=client, glossary_terms=terms).prepare(batch)
    assert '"read_note"' in official.messages[-1]["content"]

    def adapt(request: PromptInput) -> list[dict[str, str]]:
        messages = request.default_messages()
        messages[0]["content"] += "\nUse short sentences."
        return messages

    adapted = translate_step(config, client=client, glossary_terms=terms, prompt=adapt).prepare(
        batch
    )
    assert '"read_note"' not in adapted.messages[-1]["content"]
    assert adapted.messages[0]["content"].endswith("Use short sentences.")
    assert not client.calls
    assert adapted.run()[0].target == "梅到了。"
    assert [call["messages"] for call in client.calls] == [adapted.messages]
