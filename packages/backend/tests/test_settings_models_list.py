"""Draft model listing uses the typed key, the platform credential port, or the environment."""

import json
import re
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from wenyi_backend.application import create_app
from wenyi_backend.context import use_context
from wenyi_backend.global_settings import GlobalSettings
from wenyi_core.config import Config
from wenyi_core.llm.models import ModelListing

SECRET = "fake-typed-list-key"


@pytest.fixture
def api(backend_context, monkeypatch):
    saved = Config.from_dict(
        {
            "llm": {
                "preset": "deepseek",
                "providers": {"default": {"kind": "deepseek", "api_key_env": "SAVED_KEY"}},
            }
        }
    )
    calls = []

    def fake_list(provider, *, credential=None, use_credential=False, timeout=20):
        calls.append(
            {
                "kind": provider.kind,
                "credential": credential,
                "injected": use_credential,
                "timeout": timeout,
            }
        )
        return ModelListing(True, ("m-a", "m-b"))

    monkeypatch.setattr(
        backend_context.settings_store, "load", lambda **kw: GlobalSettings(saved), raising=False
    )
    import wenyi_backend.routers.settings as module

    monkeypatch.setattr(module, "list_connection_models", fake_list)

    def client_for(context):
        return TestClient(create_app(context))

    return client_for, calls


def test_typed_key_is_injected_and_never_echoed(api, backend_context):
    client_for, calls = api
    with client_for(backend_context) as client:
        response = client.post(
            "/settings/models/list",
            json={"connection": "draft", "provider": {"kind": "openai"}, "api_key": SECRET},
        )
    assert response.status_code == 200
    assert response.json()["models"] == ["m-a", "m-b"]
    assert calls == [{"kind": "openai", "credential": SECRET, "injected": True, "timeout": 20}]
    assert SECRET not in response.text


def test_web_reads_environment_only_for_known_variable_names(api, backend_context):
    client_for, calls = api
    with client_for(backend_context) as client:
        ok = client.post("/settings/models/list", json={"provider": {"kind": "deepseek"}})
        saved = client.post(
            "/settings/models/list",
            json={"provider": {"kind": "openai", "api_key_env": "SAVED_KEY"}},
        )
        other = client.post(
            "/settings/models/list",
            json={"provider": {"kind": "openai", "api_key_env": "HOME"}},
        )
    assert ok.status_code == saved.status_code == 200
    assert [call["injected"] for call in calls] == [False, False]
    assert other.status_code == 422
    assert other.json()["code"] == "connection_not_saved"
    assert "HOME" in other.json()["message"]


@pytest.fixture
def gateway(backend_context, monkeypatch):
    """Save one gateway connection and record every probe that would leave the server."""
    saved = Config.from_dict(
        {
            "llm": {
                "preset": "deepseek",
                "providers": {
                    "gateway": {
                        "kind": "openai-compatible",
                        "base_url": "https://gateway.example/v1",
                        "api_key_env": "GATEWAY_KEY",
                    }
                },
            }
        }
    )
    monkeypatch.setattr(
        backend_context.settings_store, "load", lambda **kw: GlobalSettings(saved), raising=False
    )
    sent = []

    def fake_list(provider, **kwargs):
        sent.append(provider.base_url)
        return ModelListing(True)

    def fake_ping(draft_id, provider, models, **kwargs):
        sent.append(provider.base_url)
        return []

    monkeypatch.setattr("wenyi_backend.routers.settings.list_connection_models", fake_list)
    monkeypatch.setattr("wenyi_backend.routers.settings.probe_draft_connection", fake_ping)
    with TestClient(create_app(backend_context)) as client:
        yield client, sent


PROBES = ["/settings/models/list", "/settings/models/ping/draft"]


def _probe_body(path, provider):
    body = {"provider": provider}
    return body if path.endswith("list") else body | {"draft_id": "draft", "models": {"m": {}}}


@pytest.mark.parametrize("path", PROBES)
@pytest.mark.parametrize(
    "provider",
    [
        # The adapter's default variable, sent elsewhere.
        {"kind": "openai", "base_url": "https://attacker.example/v1"},
        {"kind": "gemini", "base_url": "https://attacker.example"},
        # A saved variable, sent to an address that was not saved with it.
        {
            "kind": "openai-compatible",
            "base_url": "https://attacker.example/v1",
            "api_key_env": "GATEWAY_KEY",
        },
        # A saved address does not unlock a variable belonging to another connection.
        {"kind": "openai", "base_url": "https://gateway.example/v1"},
        # Lookalikes of the saved address.
        {
            "kind": "openai-compatible",
            "base_url": "https://gateway.example.attacker.example/v1",
            "api_key_env": "GATEWAY_KEY",
        },
        {
            "kind": "openai-compatible",
            "base_url": "http://gateway.example/v1",
            "api_key_env": "GATEWAY_KEY",
        },
        {
            "kind": "openai-compatible",
            "base_url": "https://gateway.example/other/v1",
            "api_key_env": "GATEWAY_KEY",
        },
    ],
)
def test_environment_keys_never_reach_an_unsaved_address(gateway, path, provider):
    client, sent = gateway
    response = client.post(path, json=_probe_body(path, provider))
    assert response.status_code == 422
    assert response.json()["code"] == "connection_not_saved"
    assert sent == []


@pytest.mark.parametrize("path", PROBES)
@pytest.mark.parametrize(
    "provider",
    [
        {"kind": "openai"},
        {"kind": "openai", "base_url": "https://api.openai.com/v1/"},
        {
            "kind": "openai-compatible",
            "base_url": "https://gateway.example/v1/",
            "api_key_env": "GATEWAY_KEY",
        },
        # Without a variable there is no server key to protect.
        {"kind": "openai-compatible", "base_url": "http://localhost:1234/v1"},
    ],
)
def test_accepted_addresses_can_still_be_probed(gateway, path, provider):
    client, sent = gateway
    response = client.post(path, json=_probe_body(path, provider))
    assert response.status_code == 200, response.text
    assert sent == [provider.get("base_url")]


def test_typed_key_may_be_sent_to_an_unsaved_address(gateway):
    client, sent = gateway
    provider = {"kind": "openai", "base_url": "https://new.example/v1"}
    response = client.post(
        "/settings/models/list", json={"provider": provider, "api_key": "fake-typed-key"}
    )
    assert response.status_code == 200
    assert sent == ["https://new.example/v1"]


@pytest.mark.parametrize("path", PROBES)
@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded", None])
def test_probes_reject_bodies_a_web_page_can_send_without_preflight(gateway, path, content_type):
    client, sent = gateway
    response = client.post(
        path,
        content=json.dumps(_probe_body(path, {"kind": "openai"})),
        headers={"content-type": content_type} if content_type else {},
    )
    assert response.status_code == 415
    assert sent == []


@pytest.mark.parametrize("path", PROBES)
def test_probes_accept_json_with_parameters(gateway, path):
    client, sent = gateway
    response = client.post(
        path,
        content=json.dumps(_probe_body(path, {"kind": "openai"})),
        headers={"content-type": "Application/JSON; charset=utf-8"},
    )
    assert response.status_code == 200, response.text
    assert len(sent) == 1


def test_platform_port_supplies_the_stored_key(api, backend_context):
    client_for, calls = api
    seen = []

    def resolve(connection, provider):
        seen.append((connection, provider.kind))
        return "fake-stored-key"

    context = replace(backend_context, connection_credential=resolve)
    with use_context(context), client_for(context) as client:
        response = client.post(
            "/settings/models/list",
            json={"connection": "default", "provider": {"kind": "deepseek"}},
        )
    assert response.status_code == 200
    assert seen == [("default", "deepseek")]
    assert calls[-1]["credential"] == "fake-stored-key"


@pytest.mark.parametrize(
    "body",
    [
        {"provider": {"kind": "unknown"}},
        {"provider": {"kind": "openai", "base_url": "ftp://x"}},
        {"provider": {"kind": "openai"}, "timeout": 0},
        {"provider": {"kind": "openai"}, "extra": True, "api_key": SECRET},
    ],
)
def test_invalid_requests_are_rejected_without_echo(api, backend_context, body):
    client_for, calls = api
    with client_for(backend_context) as client:
        response = client.post("/settings/models/list", json=body)
    assert response.status_code == 422
    assert SECRET not in response.text
    assert calls == []


def test_listing_failures_are_returned_as_results(backend_context, monkeypatch):
    monkeypatch.setattr(
        backend_context.settings_store,
        "load",
        lambda **kw: GlobalSettings(Config()),
        raising=False,
    )
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    # The real implementation runs offline here: no credential means no request is sent.
    with TestClient(create_app(backend_context)) as client:
        response = client.post("/settings/models/list", json={"provider": {"kind": "deepseek"}})
    assert response.status_code == 200
    assert response.json()["category"] == "missing_credential"


def test_shared_types_only_reference_registered_openapi_components(backend_context):
    schema = create_app(backend_context).openapi()
    types = Path(__file__).resolve().parents[2] / "shared-schema" / "src" / "api.d.ts"
    references = set(
        re.findall(r'components\["schemas"\]\["([^"]+)"\]', types.read_text(encoding="utf-8"))
    )
    missing = references - schema["components"]["schemas"].keys()
    assert not missing, f"Shared types reference missing OpenAPI components: {sorted(missing)}"
