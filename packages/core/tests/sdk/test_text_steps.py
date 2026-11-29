"""Public, project-free text steps as used by a Python host."""

import json

import pytest
from wenyi_core.config import Config
from wenyi_core.llm.providers.fake import FakeClient
from wenyi_core.models.glossary import GlossaryTerm
from wenyi_core.sdk.steps import Passage, apply_step
from wenyi_core.sdk.steps.models import polish_step, translate_step


def test_external_draft_custom_step_then_polish_only_one_passage(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    batch = (
        Passage("ch1:4", "Not at the watch station.", "在观察站。"),
        Passage("ch1:7", "123", "123"),
        Passage("ch1:9", "Keep this source private.", "未选中的译文"),
    )
    corrected = apply_step(batch, lambda rows: {rows[0].id: "不在值班站。"}, only="ch1:4")
    client = FakeClient(handler=lambda *_: '{"polished":["不在值班站。"]}')
    polish = polish_step(
        Config(source_lang="en", target_lang="zh"),
        client=client,
        glossary_terms=[GlossaryTerm("watch station", "值班站")],
        style="Terse dialogue",
    )
    result = apply_step(corrected, polish, only="ch1:4")

    assert [call["operation"] for call in client.calls] == ["polish.body"]
    messages = client.calls[0]["messages"]
    assert [message["role"] for message in messages] == ["system", "user"]
    user = messages[-1]["content"]
    assert "[0] Source: Not at the watch station.\n    Translation: 不在值班站。" in user
    assert "watch station → 值班站" in user and "Terse dialogue" in user
    assert all(text not in user for text in ("在观察站。", batch[2].source, batch[2].target))
    assert result == corrected and result[1:] == batch[1:]
    assert batch[0].target == "在观察站。"
    assert not list(tmp_path.iterdir())


def test_translate_polish_and_replace_with_a_python_callable():
    config = Config(source_lang="en", target_lang="zh")
    replies = {
        "translation.body": {"translations": ["初稿"]},
        "polish.body": {"polished": ["定稿"]},
    }
    client = FakeClient(handler=lambda _, operation, __: json.dumps(replies[operation]))
    batch = (Passage("b", "Body."), Passage("c", "Omitted.", ""), Passage("a", "End.", "结尾"))
    translate = translate_step(config, client=client, context="Recent passage")
    drafted = apply_step(batch, translate)
    assert [p.target for p in drafted] == ["初稿", "", "结尾"]
    assert apply_step(drafted, translate) == drafted
    assert "Recent passage" in client.calls[0]["messages"][-1]["content"]
    polished = apply_step(drafted, polish_step(config, client=client), only=("c", "b"))
    assert [p.target for p in polished] == ["定稿", "", "结尾"]
    assert [call["operation"] for call in client.calls] == ["translation.body", "polish.body"]
    assert "Omitted." not in client.calls[1]["messages"][-1]["content"]

    def house_edit(rows):
        assert [p.id for p in rows] == ["b", "a"]
        return {"a": "终", "b": "修订"}

    alternate = apply_step(drafted, house_edit, only=["a", "b"])
    assert [(p.id, p.target) for p in alternate] == [("b", "修订"), ("c", ""), ("a", "终")]
    assert drafted[0].target == "初稿" and batch[0].target is None


def test_model_step_keeps_its_bound_configuration_and_terms():
    config = Config(source_lang="en", target_lang="zh")
    terms = [GlossaryTerm("station", "值班站")]
    client = FakeClient(handler=lambda *_: '{"translations":["值班站"]}')
    translate = translate_step(config, client=client, glossary_terms=terms)
    terms[0].target = "CHANGED"
    config.source_lang = "auto"
    config.set_prompt_genre("academic")
    apply_step((Passage("p", "The station."),), translate)
    system, user = client.calls[0]["messages"]
    assert "literary translator" in system["content"]
    assert "station → 值班站" in user["content"] and "CHANGED" not in user["content"]


def test_validate_selection_before_invoking_step():
    def unexpected(_):
        pytest.fail("Invalid or empty selection must not call a step")

    batch = (Passage("a", "Text"),)
    assert apply_step(batch, unexpected, only=[]) == batch
    assert apply_step([], unexpected) == ()
    with pytest.raises(ValueError, match="Duplicate passage ID"):
        apply_step(batch * 2, unexpected)
    with pytest.raises(ValueError, match="Unknown passage IDs"):
        apply_step(batch, unexpected, only=["b"])


@pytest.mark.parametrize(
    ("output", "error"),
    [
        ({}, ValueError),
        ({"b": "wrong passage"}, ValueError),
        ({"a": "valid", "b": "extra"}, ValueError),
        ({"a": None}, TypeError),
        (["by position"], TypeError),
    ],
)
def test_invalid_step_results_cannot_partially_replace_a_batch(output, error):
    batch = (Passage("a", "Text", "draft"), Passage("b", "Other", "saved"))
    with pytest.raises(error):
        apply_step(batch, lambda _: output, only="a")
    assert [p.target for p in batch] == ["draft", "saved"]


def test_no_implicit_detection_translation_or_work_on_blank_drafts():
    client = FakeClient()
    for factory in (translate_step, polish_step):
        with pytest.raises(ValueError, match="explicit source language"):
            factory(Config(), client=client)
    polish = polish_step(Config(source_lang="en"), client=client)
    with pytest.raises(ValueError, match="requires a draft.*missing"):
        apply_step([Passage("ok", "One", "一"), Passage("missing", "Two")], polish)
    blank = (Passage("blank", "Suppressed.", ""),)
    assert apply_step(blank, polish) == blank
    assert not client.calls


@pytest.mark.parametrize("items", [[], ["one", "extra"], [None], [""], ["   "]])
def test_invalid_model_polish_is_not_a_successful_candidate(items):
    client = FakeClient(handler=lambda *_: json.dumps({"polished": items}))
    batch = (Passage("a", "Original", "Original draft"),)
    with pytest.raises(ValueError, match="one nonblank string"):
        apply_step(batch, polish_step(Config(source_lang="en"), client=client))
    assert batch[0].target == "Original draft"
    assert len(client.calls) == 1


def test_standalone_polish_propagates_provider_failure():
    def unavailable(*_):
        raise RuntimeError("provider unavailable")

    client = FakeClient(handler=unavailable)
    with pytest.raises(RuntimeError, match="provider unavailable"):
        apply_step(
            [Passage("a", "Text", "draft")], polish_step(Config(source_lang="en"), client=client)
        )
    assert len(client.calls) == 1
