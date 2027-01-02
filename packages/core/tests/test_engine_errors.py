"""What a program that uses the engine has to catch, whichever provider and key it uses."""

from __future__ import annotations

import json
import sqlite3

import httpx
import pytest
import wenyi_core as wy
from google.genai.errors import ClientError
from wenyi_core.errors import MissingKeyError, ProjectFileError, UnsupportedLanguageError
from wenyi_core.llm.providers.gemini import GeminiClient
from wenyi_core.llm.registry import provider_spec
from wenyi_core.llm.retrying import EmptyResponseError

from tests.engine_fixtures import numbered

KEY = "fake-key-of-this-test"


@pytest.fixture(autouse=True)
def _keys(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", KEY)
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    monkeypatch.setattr("wenyi_core.llm.limits.RequestLimits.wait_for_retry", lambda self, s: None)


def translations(messages) -> str:
    texts = numbered(messages[-1]["content"], "paragraphs to translate]")
    return json.dumps({"translations": [f"译{text}" for text in texts]}, ensure_ascii=False)


def own(call, **settings) -> wy.Engine:
    return wy.Engine(wy.Model("company", call=call, max_retries=0, **settings), "en", "zh")


def http_error(status: int) -> httpx.HTTPStatusError:
    response = httpx.Response(status, request=httpx.Request("POST", "https://x.invalid"))
    return httpx.HTTPStatusError("refused", request=response.request, response=response)


# Requests.


@pytest.mark.parametrize("status", [401, 402, 503])
@pytest.mark.parametrize("passed", [False, True], ids=["environment", "passed"])
def test_a_failed_request_is_one_error_wherever_the_key_came_from(monkeypatch, passed, status):
    def refuse(self, *args, **kwargs):  # Google's errors have no ``status_code``.
        raise ClientError(status, {"error": {"code": status, "message": f"{KEY} refused"}})

    monkeypatch.setattr(GeminiClient, "_request", refuse)
    model = wy.Model("gemini", api_key=KEY if passed else None, max_retries=0)
    with pytest.raises(wy.ProviderRequestError) as caught:
        wy.Engine(model, "en", "zh").translate(["Hello there."])
    assert isinstance(caught.value, wy.WenyiError)
    assert caught.value.status_code == status
    assert KEY not in str(caught.value)
    # The provider's own words help to find the mistake, but may repeat a key that was passed.
    assert isinstance(caught.value.__cause__, ClientError) is not passed


def test_models_of_a_configuration_file_fail_in_the_same_way(monkeypatch, tmp_path):
    def refuse(self, *args, **kwargs):
        raise http_error(402)

    monkeypatch.setattr(provider_spec("deepseek").adapter_type(), "_request", refuse)
    (tmp_path / "config.yaml").write_text("language: {source: en, target: zh}\n", encoding="utf-8")
    with pytest.raises(wy.ProviderRequestError) as caught:
        wy.Engine.from_config(tmp_path / "config.yaml").translate(["Hello there."])
    assert caught.value.status_code == 402


@pytest.mark.parametrize(
    "error, status, reason",
    [
        (http_error(402), 402, None),
        (http_error(429), 429, "http_429"),
        (ConnectionError("reset"), None, "connection"),
        (TimeoutError("slow"), None, "timeout"),
        (httpx.UnsupportedProtocol("no scheme"), None, None),
    ],
    ids=lambda value: type(value).__name__ if isinstance(value, Exception) else str(value),
)
def test_requests_of_an_own_provider_fail_in_the_same_way(error, status, reason):
    def call(messages, model):
        raise error

    with pytest.raises(wy.ProviderRequestError) as caught:
        own(call).translate(["Hello there."])
    assert (caught.value.status_code, caught.value.reason) == (status, reason)
    chain: list[BaseException] = [caught.value]
    while (cause := chain[-1].__cause__) is not None:
        chain.append(cause)
    assert error in chain


def test_the_words_of_an_own_provider_are_kept():
    """They are all that a log shows of it, and Wenyi knows no key that they could repeat."""

    class NoCredit(Exception):
        status_code = 402

    def call(messages, model):
        raise NoCredit("the credit is gone")

    with pytest.raises(wy.ProviderRequestError, match="status=402: NoCredit: the credit is gone$"):
        own(call).translate(["Hello there."])


def test_the_words_of_an_own_provider_are_left_out_beside_a_key_that_was_passed():
    def call(messages, model):
        raise ConnectionError(f"{KEY} refused")

    models = {"translate": wy.Model("company", call=call, max_retries=0)}
    with pytest.raises(wy.ProviderRequestError) as caught:
        wy.Engine(wy.Model("deepseek", api_key=KEY), "en", "zh", models=models).translate(["Hi."])
    assert KEY not in str(caught.value) and caught.value.__cause__ is None


def test_a_mistake_in_an_own_provider_is_shown_as_it_is():
    def call(messages, model):
        raise KeyError("text")

    with pytest.raises(KeyError):
        own(call).translate(["Hello there."])


def test_a_request_that_fails_in_the_last_attempts_is_no_unusable_reply():
    """Paragraphs are asked for one by one after unusable replies; the credit may end there."""
    asked = []

    def call(messages, model):
        asked.append(messages)
        if len(numbered(messages[-1]["content"], "paragraphs to translate]")) == 1:
            raise http_error(402)
        return '{"translations": []}'

    with pytest.raises(wy.ProviderRequestError) as caught:
        own(call).translate(["Hello there.", "Good bye."])
    assert caught.value.status_code == 402 and len(asked) == 4


@pytest.mark.parametrize("passed", [False, True], ids=["environment", "passed"])
def test_an_empty_reply_is_unusable_wherever_the_key_came_from(monkeypatch, passed):
    def nothing(self, *args, **kwargs):
        raise EmptyResponseError("content is empty")

    monkeypatch.setattr(GeminiClient, "_request", nothing)
    model = wy.Model("gemini", api_key=KEY if passed else None, max_retries=0)
    engine = wy.Engine(model, "en", "zh")
    [kept] = engine.polish([wy.Unit("Hello there.", target="你好。")])
    assert str(kept) == "你好。"
    with pytest.raises(EmptyResponseError) as caught:
        engine.ask("Anything")
    assert isinstance(caught.value, wy.ProviderRequestError)


# Settings and files.


def test_a_missing_key_has_an_error_of_its_own(monkeypatch):
    for variable in ("DEEPSEEK_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(variable, raising=False)
    mixed = wy.Model("deepseek", fallback=wy.Model("openrouter/x/y", api_key=KEY))
    for model in ("deepseek", "gemini", mixed):
        with pytest.raises(wy.WenyiError, match="is not set") as caught:
            wy.Engine(model, "en", "zh")
        assert isinstance(caught.value, MissingKeyError) and isinstance(caught.value, RuntimeError)
        assert caught.value.code == "missing_api_key"


@pytest.mark.parametrize("source, target", [("en", "xx-nope"), ("xx-nope", "zh"), ("zh", "zh")])
def test_languages_that_cannot_be_used_have_an_error_of_their_own(source, target):
    with pytest.raises(wy.WenyiError) as caught:
        wy.Engine("deepseek", source, target)
    assert isinstance(caught.value, UnsupportedLanguageError)
    assert isinstance(caught.value, ValueError) and caught.value.code == "unsupported_language"


def test_files_that_are_no_project_have_an_error_of_their_own(tmp_path):
    units = [wy.Unit("Hello.")]
    damaged, foreign, other = (tmp_path / name for name in ("damaged", "foreign", "other"))
    damaged.write_bytes(b"This is no database. " * 50)
    with sqlite3.connect(foreign) as database:
        database.execute("CREATE TABLE notes (text)")
    database.close()
    wy.Project(other, units, languages=("en", "ja")).close()
    for path, message in (
        (damaged, "damaged"),
        (foreign, "not a Wenyi project"),
        (other, "Use another project file"),
    ):
        before = path.read_bytes()
        with pytest.raises(wy.WenyiError, match=message) as caught:
            wy.Project(path, units, languages=("en", "zh"))
        assert isinstance(caught.value, ProjectFileError) and isinstance(caught.value, ValueError)
        assert caught.value.code == "project_file_unusable"
        assert path.read_bytes() == before


def test_a_project_in_use_is_not_called_damaged(tmp_path, monkeypatch):
    path = tmp_path / "p.wenyi"
    wy.Project(path, [wy.Unit("Hello.")]).close()
    writer = sqlite3.connect(path, isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")

    class Impatient(sqlite3.Connection):
        def execute(self, sql, *arguments):
            return super().execute(
                "PRAGMA busy_timeout = 1" if "busy_timeout" in sql else sql, *arguments
            )

    connect = sqlite3.connect
    monkeypatch.setattr(
        sqlite3, "connect", lambda *args, **options: connect(*args, **options, factory=Impatient)
    )
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        wy.Project(path)
    writer.close()
