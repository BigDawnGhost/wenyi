"""Host-owned inference, both completely independent and through official Core tasks."""

import json
from collections.abc import Callable, MutableMapping
from dataclasses import replace
from typing import cast

import pytest
from wenyi_core.config import Config
from wenyi_core.sdk.books import open_workflow
from wenyi_core.sdk.clients import ModelReply, ModelRequest, UsageSample, model_client
from wenyi_core.sdk.prompts import PromptStage, with_prompts, workflow_prompt_namespace
from wenyi_core.sdk.steps import Passage, apply_step
from wenyi_core.sdk.steps.models import translate_step
from wenyi_core.sdk.tasks import ModelTasks


def test_host_model_works_without_a_registered_provider(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("External inference must not construct a routed client or provider")

    monkeypatch.setattr("wenyi_core.sdk.steps.models.build_client", forbidden)
    monkeypatch.setattr("wenyi_core.sdk.tasks.build_client", forbidden)
    called = []
    cancellations = []

    def generate(request: ModelRequest):
        called.append(request)
        message = cast(MutableMapping[str, str], request.messages[-1])
        with pytest.raises(TypeError):
            message["content"] = "mutate"
        if request.operation == "translation.title":
            return ModelReply('{"titles":["港口"]}', UsageSample(3, 2, 5))
        return '{"translations":["潮汐"]}'

    model = model_client(generate, cancel=lambda: cancellations.append(True))
    config = Config(source_lang="en", target_lang="zh")
    book = (Passage("p", "Tide."),)
    request = translate_step(config, client=model).prepare(book)
    assert not called
    assert request.run() == (replace(book[0], target="潮汐"),)
    assert list(called[0].messages) == request.messages
    assert ModelTasks(config, client=model).translate_titles(["Harbor"]) == ["港口"]
    assert [call.operation for call in called] == ["translation.body", "translation.title"]
    assert all(call.json_mode for call in called)
    model.cancel()
    assert cancellations == [True]
    assert model.usage_summary()["totals"]["calls"] == 1
    assert model.usage_summary()["totals"]["total_tokens"] == 5

    def direct(batch):
        return {p.id: p.source.upper() for p in batch}

    assert apply_step(book, direct)[0].target == "TIDE." and len(called) == 2


def test_custom_model_isolated_from_other_models_and_prompt_profiles(tmp_path):
    source = tmp_path / "test.txt"
    source.write_text("Open the hatch.", encoding="utf-8")
    config = Config.from_dict(
        {
            "language": {"source": "en", "target": "zh"},
            "paths": {"state_dir": str(tmp_path / "state")},
            "pipeline": {"book_understanding": False, "polish": False},
        }
    )
    calls = []

    def generate(req):
        assert req.operation == "analysis.style"
        calls.append(req.operation)
        return json.dumps({"tone": "formal", "style_guide": "Terse"})

    for version in ("local-A", "local-A", "local-B"):
        with open_workflow(source, config, client=model_client(generate, revision=version)) as book:
            book.prepare()
    assert calls == ["analysis.style", "analysis.style"]
    first = model_client(generate, revision="local-A")
    second = model_client(generate, revision="local-B")
    replacements = {PromptStage.ANALYSIS_STYLE: lambda _: None}
    assert workflow_prompt_namespace(with_prompts(first, replacements, revision="v1")) != (
        workflow_prompt_namespace(with_prompts(second, replacements, revision="v1"))
    )
    with pytest.raises(ValueError, match="model revision"):
        with open_workflow(source, config, client=model_client(generate)):
            pytest.fail("Must not reuse the default book ledger")


def test_invalid_adapter_never_runs_built_in_inference():
    with pytest.raises(TypeError):
        model_client(cast(Callable[[ModelRequest], str | ModelReply], None))
    with pytest.raises(ValueError, match="revision"):
        model_client(lambda _: "", revision="")
    client = model_client(lambda _: cast(str, {"titles": ["not raw text"]}))
    with pytest.raises(TypeError, match="text"):
        client.complete([], operation="translation.title")


def test_host_error_is_not_a_leaky_or_empty_successful_analysis(caplog):
    from wenyi_core.sdk.clients import ModelCallError

    def failing(request):
        raise RuntimeError("private source excerpt")

    tasks = ModelTasks(Config(source_lang="en"), client=model_client(failing))
    with pytest.raises(ModelCallError) as failure:
        tasks.analyze_style("A short synthetic sample")
    assert "private source excerpt" not in str(failure.value) + caplog.text
