"""Choosing models in Python: names, settings, own providers and fallbacks."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
from pathlib import Path

import httpx
import pytest
import wenyi_core as wy
from wenyi_core.engine import TASKS
from wenyi_core.llm.connection import connect_models
from wenyi_core.llm.operation_names import OPERATION_NAMES
from wenyi_core.llm.router import RoutedLLMClient

from tests.engine_books import BookModel, member, write_book


@pytest.fixture(autouse=True)
def _keys(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "deepseek-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "openrouter-key")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr("wenyi_core.llm.limits.RequestLimits.wait_for_retry", lambda self, s: None)


def answer(*translations: str) -> str:
    return json.dumps({"translations": list(translations)}, ensure_ascii=False)


def route(engine: wy.Engine, operation: str = "translation.body"):
    assert isinstance(engine.llm, RoutedLLMClient)
    return engine.llm.routes[operation]


def test_a_name_is_enough(monkeypatch):
    engine = wy.Engine("deepseek", "en", "zh")
    assert route(engine).provider_kind == "deepseek" and route(engine).model
    assert route(wy.Engine("ollama/qwen3:14b", "en", "zh")).model == "qwen3:14b"
    assert route(wy.Engine("openrouter/google/x", "en", "zh")).model == "google/x"
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY"):
        wy.Engine("deepseek", "en", "zh")


@pytest.mark.parametrize(
    "name, message",
    [
        ("depseek", "Unknown provider: depseek; available: deepseek"),
        ("openai-compatible", "write 'openai-compatible/model-name'"),
        ("my company/x", "write 'provider' or 'provider/model'"),
        ("function/x", "call="),
    ],
)
def test_unusable_names_say_what_to_write(name, message):
    with pytest.raises((ValueError, RuntimeError), match=message):
        wy.Engine(name, "en", "zh")


def test_settings_reach_the_provider_and_keys_stay_secret():
    model = wy.Model(
        "openai-compatible/vendor/some-model",
        api_key="from-a-vault",
        base_url="https://example.invalid/v1",
        timeout=30,
        max_retries=1,
        max_concurrency=3,
        options={"temperature": 0.2},
    )
    engine = wy.Engine(model, "en", "zh")
    assert isinstance(engine.llm, RoutedLLMClient)
    [provider] = engine.llm.config.providers.values()
    assert (provider.timeout, provider.max_retries, provider.max_concurrency) == (30, 1, 3)
    assert route(engine).endpoint == "https://example.invalid/v1"
    assert json.loads(route(engine).options_json)["request_overrides"] == {"temperature": 0.2}
    assert engine.llm.adapter("openai-compatible").api_key() == "from-a-vault"
    assert "vault" not in repr(model) and "vault" not in engine.llm.config.model_dump_json()
    with pytest.raises(ValueError, match="api_key for 'deepseek' is empty"):
        wy.Model("deepseek", api_key=" ")


def test_options_need_no_knowledge_of_the_adapter():
    def options(name, **settings):
        model = wy.Model(name, api_key="k", **settings)
        return json.loads(route(wy.Engine(model, "en", "zh")).options_json)

    assert options("deepseek", options={"temperature": 0.2})["extra_body"] == {"temperature": 0.2}
    assert options("gemini", options={"temperature": 0.2})["temperature"] == 0.2
    assert options("ollama/x", options={"temperature": 0.2})["request_overrides"] == {
        "temperature": 0.2
    }
    assert options("deepseek", thinking="off")["thinking"] is False
    assert options("openai/x", thinking="low")["reasoning_effort"] == "low"
    styled = {"reasoning_style": "deepseek"}
    assert options("ollama/x", thinking="high", options=styled)["reasoning_effort"] == "high"
    with pytest.raises(ValueError, match="does not support thinking='huge'; use off, "):
        options("deepseek", thinking="huge")
    with pytest.raises(ValueError, match="does not support thinking='low'; set it in options"):
        options("ollama/x", thinking="low")
    with pytest.raises(ValueError, match="Reserved model option: api_key"):
        options("deepseek", options={"api_key": "x"})


def test_a_passed_key_does_not_hide_the_environment_of_others(monkeypatch):
    models = {"review": wy.Model("gemini", api_key="gemini-key")}
    engine = wy.Engine("deepseek", "en", "zh", models=models)
    assert isinstance(engine.llm, RoutedLLMClient)
    assert engine.llm.adapter("deepseek").api_key() == "deepseek-key"
    assert engine.llm.adapter("gemini").api_key() == "gemini-key"
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY"):
        wy.Engine("deepseek", "en", "zh", models=models)


def test_tasks_choose_their_models_by_method_name():
    engine = wy.Engine(
        "deepseek", "en", "zh", models={"extract_terms": "ollama/small", "align": "ollama/tiny"}
    )
    assert route(engine, "glossary.extract").model == "small"
    assert route(engine, "annotation.align").model == "tiny"
    assert route(engine, "polish.body").provider_kind == "deepseek"
    with pytest.raises(ValueError, match="Unknown task 'terms' in models; use translate, align"):
        wy.Engine("deepseek", "en", "zh", models={"terms": "ollama/small"})
    with pytest.raises(TypeError, match="models="):
        wy.Engine(engine.llm, "en", "zh", models={"align": "ollama/tiny"})
    covered = {operation for task in TASKS.values() for operation in task.operations}
    assert set(OPERATION_NAMES) - covered == {"language.detect"}
    assert all(callable(getattr(wy.Engine, name)) for name in TASKS)


def test_one_provider_can_be_used_with_different_settings():
    slow = wy.Model("deepseek", timeout=900, fallback="deepseek/other")
    client = connect_models(slow, {"polish.body": wy.Model("deepseek", options={"top_p": 0.5})})
    assert list(client.config.providers) == ["deepseek", "deepseek-2"]
    assert client.config.providers[client.routes["translation.body"].provider].timeout == 900
    assert "top_p" in client.routes["polish.body"].options_json
    same = connect_models("deepseek", {"polish.body": wy.Model("deepseek")})
    assert list(same.config.providers) == ["deepseek"]


# Providers of your own.


def test_a_function_is_a_provider(tmp_path):
    asked = []

    def ask_company(messages, model):
        asked.append((messages[0]["role"], model))
        messages[0]["content"] = "changed"  # The engine's messages are not affected.
        return wy.Reply(answer("你好"), input_tokens=12, output_tokens=3)

    engine = wy.Engine(wy.Model("company/large", call=ask_company), "en", "zh")
    assert [str(text) for text in engine.translate(["Hello there."])] == ["你好"]
    assert engine.ask_json("Anything", label="my.step") == {"translations": ["你好"]}
    assert asked == [("system", "large"), ("user", "large")]
    assert engine.usage() == {
        "total": {"requests": 2, "input_tokens": 24, "output_tokens": 6},
        "company/large": {"requests": 2, "input_tokens": 24, "output_tokens": 6},
        "translation.body": {"requests": 1, "input_tokens": 12, "output_tokens": 3},
        "my.step": {"requests": 1, "input_tokens": 12, "output_tokens": 3},
    }


class RequestsTimeout(OSError):
    """Like requests.exceptions.ReadTimeout, which is no TimeoutError."""


Timeout = type("Timeout", (RequestsTimeout,), {})
_RESPONSE = httpx.Response(429, request=httpx.Request("POST", "https://x.invalid"))


@pytest.mark.parametrize(
    "failure",
    [
        ConnectionError("reset"),
        TimeoutError("slow"),
        httpx.ConnectError("no route"),
        httpx.HTTPStatusError("busy", request=_RESPONSE.request, response=_RESPONSE),
        urllib.error.URLError("no route"),
        type("ReadTimeout", (Timeout,), {})("slow"),
    ],
    ids=lambda error: type(error).__name__,
)
def test_temporary_failures_are_repeated(failure):
    replies = iter([failure, "", answer("你好")])

    def unreliable(messages, model):
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply

    engine = wy.Engine(wy.Model("company", call=unreliable), "en", "zh")
    assert str(engine.translate(["Hello there."])[0]) == "你好"


def test_mistakes_are_not_repeated():
    calls = []

    def broken(messages, model):
        calls.append(model)
        raise KeyError("text")

    with pytest.raises(KeyError):
        wy.Engine(wy.Model("company", call=broken), "en", "zh").translate(["Hello there."])
    assert calls == ["company"]
    with pytest.raises(TypeError, match="returns text or wy.Reply, not dict"):
        wy.Engine(wy.Model("company", call=lambda m, n: {}), "en", "zh").ask("Hi")  # type: ignore[arg-type,return-value]
    with pytest.raises(ValueError, match="api_key, timeout has no effect"):
        wy.Model("company", call=broken, api_key="x", timeout=3)


def test_the_fallback_answers_when_the_first_model_keeps_failing():
    def down(messages, model):
        raise ConnectionError("down")

    backup = wy.Model("backup/b", call=lambda messages, model: answer("备用"))
    model = wy.Model("company/a", call=down, max_retries=1, fallback=backup)
    engine = wy.Engine(model, "en", "zh")
    assert str(engine.translate(["Hello there."])[0]) == "备用"
    assert "backup/b" in engine.usage()


def test_concurrency_is_limited():
    lock, running, peak = threading.Lock(), 0, 0

    def busy(messages, model):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.03)
        with lock:
            running -= 1
        return answer("译")

    engine = wy.Engine(wy.Model("company", call=busy, max_concurrency=2), "en", "zh")
    jobs = [[f"Line number {i}."] for i in range(8)]
    assert len(list(wy.parallel(engine.translate, jobs, max_workers=8))) == 8
    assert peak == 2


def test_two_own_providers_share_the_built_in_workflow(tmp_path):
    book, asked = BookModel(), {"large": set(), "small": set()}

    def ask(messages, model):
        text = messages[0]["content"] + messages[-1]["content"]
        hints = {
            "title translator": "translation.title",
            "chapter digest writer": "synopsis.chapter",
            "synopsis writer": "synopsis.book",
            "pre-translation analyst": "analysis.style",
            "extractor": "glossary.extract",
            "INPUT JSON": "annotation.align",
            "paragraphs to translate": "translation.body",
        }
        operation = next(name for hint, name in hints.items() if hint in text)
        asked[model].add(operation)
        return book.scripted.complete(messages, operation=operation)

    engine = wy.Engine(
        wy.Model("company/large", call=ask),
        "en",
        "zh",
        models={"extract_terms": wy.Model("local/small", call=ask)},
    )
    write_book(tmp_path / "book.epub")
    flow = wy.BookWorkflow(engine, folder=tmp_path / "work", review=False, polish=False)
    flow.run(tmp_path / "book.epub", tmp_path / "out.epub")
    assert asked["small"] == {"glossary.extract"}
    assert "translation.body" in asked["large"]
    assert "译Second." in member(tmp_path / "out.epub", "2.xhtml")


def test_the_configuration_of_the_applications_can_be_used(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(
        "language: {source: en, target: ja}\n"
        "llm:\n"
        "  preset: deepseek\n"
        "  providers: {local: {kind: ollama}}\n"
        "  models: {local/small: {}}\n"
        "  routes: {glossary.extract: {model: local/small}}\n",
        encoding="utf-8",
    )
    engine = wy.Engine.from_config(path)
    assert (engine.source, engine.target) == ("en", "ja")
    assert route(engine, "glossary.extract").model == "small"
    assert wy.Engine.from_config(path, target="zh").target == "zh"


def test_single_steps_accept_the_same_models():
    model = wy.Model("company", call=lambda messages, name: answer("你好"))
    assert str(wy.Translator(model, "en", "zh").translate(["Hello."])[0]) == "你好"
    detect = wy.Model("company", call=lambda messages, name: '{"language": "ja"}')
    assert wy.detect_language(detect, "これは本です。") == "ja"


def test_saved_files_never_contain_a_key(tmp_path):
    key = "secret-from-a-vault"
    engine = wy.Engine(wy.Model("deepseek", api_key=key), "en", "zh")
    engine.open(tmp_path / "p.wenyi", [wy.Unit("Hi.")]).close()
    wy.BookWorkflow(engine, folder=tmp_path / "work")
    assert not [
        p for p in Path(tmp_path).rglob("*") if p.is_file() and key.encode() in p.read_bytes()
    ]
