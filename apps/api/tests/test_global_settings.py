"""Shared registration, per-project model choices and frozen execution contracts."""

# ruff: noqa: F811

from __future__ import annotations

import json
from copy import deepcopy

import pytest
from api_test_support import new_project
from type_helpers import must
from wenyi_api import dal
from wenyi_api.db import get_pool
from wenyi_backend.context import current_context
from wenyi_backend.execution.bindings import build_config_for
from wenyi_backend.model_registry import rename_model_references


@pytest.fixture(autouse=True)
def reset_settings(api):
    with get_pool().connection() as conn:
        conn.execute("DELETE FROM application_settings")
    yield
    with get_pool().connection() as conn:
        conn.execute("DELETE FROM projects")
        conn.execute("DELETE FROM application_settings")


def payload(response, *, config=None, **kwargs):
    return {
        "yaml": json.dumps(config or response["effective"]),
        "revision": response["revision"],
        "default_template": response["default_template"],
        **kwargs,
    }


def test_shared_registry_persists_and_projects_only_save_selections(api):
    client, _ = api
    global_config = client.get("/settings").json()
    document = global_config["effective"]
    ref = "fake/extra-model"
    document["llm"]["models"][ref] = {}
    saved = client.put("/settings", json=payload(global_config))
    assert saved.status_code == 200, saved.text
    assert saved.json()["revision"] == 1
    assert ref in client.get("/settings").json()["effective"]["llm"]["models"]
    pid = new_project(api)
    config = client.get(f"/projects/{pid}/config").json()
    assert set(config["effective"]["llm"]) == {"routes", "budget"}
    assert config["registered_models"][ref]["model"] == "extra-model"
    config["effective"]["llm"]["routes"] = {"translation.body": {"model": ref}}
    assert (
        client.put(
            f"/projects/{pid}/config", json={"yaml": json.dumps(config["effective"])}
        ).status_code
        == 200
    )
    assert set(must(dal.get_project(pid))["config"]["llm"]) == {"routes", "budget"}
    other = new_project(api)
    other_routes = client.get(f"/projects/{other}/config").json()["effective"]["llm"]["routes"]
    assert other_routes["translation.body"]["model"] != ref
    # An empty project route map restores the explicit global routes for the project.
    config["effective"]["llm"]["routes"] = {}
    assert (
        client.put(
            f"/projects/{pid}/config", json={"yaml": json.dumps(config["effective"])}
        ).json()["effective"]["llm"]["routes"]
        == other_routes
    )


@pytest.mark.parametrize("primary", ["fake/plain", "gemini/gemini-3-pro-preview"])
def test_project_model_switch_requires_explicit_clear_of_incompatible_thinking(api, primary):
    client, _ = api
    operation = "translation.body"
    default_model = "deepseek/deepseek-flash"
    global_config = client.get("/settings").json()
    global_config["effective"]["llm"] = {
        "preset": "deepseek",
        "providers": {"fake": {"kind": "fake"}, "gemini": {"kind": "gemini"}},
        "models": {"fake/plain": {}, "gemini/gemini-3-pro-preview": {}},
        "routes": {operation: {"model": default_model, "thinking": "max", "fallbacks": [primary]}},
        "budget": {"max_requests": 21, "max_tokens": 400},
    }
    saved = client.put("/settings", json=payload(global_config))
    assert saved.status_code == 200, saved.text
    pid = new_project(api)
    endpoint = f"/projects/{pid}/config"
    initial = client.get(endpoint).json()["effective"]
    assert initial["llm"]["routes"][operation]["thinking"] == "max"

    route = {"model": primary, "fallbacks": []}
    document = {"llm": {"routes": {operation: route}, "budget": {"max_requests": 8}}}
    for method, path in ((client.post, endpoint + "/validate"), (client.put, endpoint)):
        response = method(path, json={"yaml": json.dumps(document)})
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "invalid_configuration"
        assert operation in response.json()["message"] and "thinking" in response.json()["message"]
    assert must(dal.get_project(pid))["config"] == {}

    route["thinking"] = None
    validated = client.post(endpoint + "/validate", json={"yaml": json.dumps(document)})
    assert validated.status_code == 200, validated.text
    assert must(dal.get_project(pid))["config"] == {}
    saved = client.put(endpoint, json={"yaml": json.dumps(document)})
    assert saved.status_code == 200, saved.text
    llm = client.get(endpoint).json()["effective"]["llm"]
    assert llm == saved.json()["effective"]["llm"] == validated.json()["effective"]["llm"]
    assert llm["routes"] == {**initial["llm"]["routes"], operation: route}
    assert llm["budget"] == {**initial["llm"]["budget"], "max_requests": 8}
    assert must(dal.get_project(pid))["config"]["llm"] == llm


@pytest.mark.parametrize(
    "key,value",
    [
        ("providers", {}),
        ("models", {}),
        ("preset", "deepseek"),
        ("quotas", {}),
        ("tiers", {"strong": "unregistered"}),
        ("default_model", "unregistered"),
        ("routes", {"translation.body": {"model": "unregistered"}}),
    ],
)
def test_project_yaml_cannot_register_models_or_select_unknown_ids(api, key, value):
    client, _ = api
    pid = new_project(api)
    for suffix, method in (("/validate", client.post), ("", client.put)):
        response = method(
            f"/projects/{pid}/config{suffix}", json={"yaml": json.dumps({"llm": {key: value}})}
        )
        assert response.status_code == 422, response.text
    assert must(dal.get_project(pid))["config"] == {}


def test_global_changes_preserve_existing_projects_and_queued_snapshots(api):
    client, _ = api
    before = client.get("/settings").json()
    created = client.post(
        "/projects",
        data={"project": json.dumps({"name": "Book", "source_lang": "en"})},
        files={"file": ("book.txt", b"A book begins.")},
    ).json()
    pid = created["id"]
    run = dal.list_jobs(pid)[0]
    original = build_config_for(current_context(), pid, run["arq_job_id"])
    document = before["effective"]
    document["pipeline"]["polish"] = False
    model_id = document["llm"]["routes"]["translation.body"]["model"]
    new = "fake/new-model"
    document["llm"]["models"][new] = document["llm"]["models"].pop(model_id)
    document["llm"]["preset"] = None
    before["effective"]["llm"] = rename_model_references(document["llm"], {model_id: new})
    changed = client.put("/settings", json=payload(before, model_renames={model_id: new}))
    assert changed.status_code == 200, changed.text
    assert build_config_for(current_context(), pid, run["arq_job_id"]).llm == original.llm
    existing = client.get(f"/projects/{pid}/config").json()
    assert existing["effective"]["pipeline"]["polish"] is True
    assert existing["registered_models"][new]["model"] == "new-model"
    second = client.post(
        "/projects",
        data={"project": json.dumps({"name": "New book"})},
        files={"file": ("new.txt", b"A different book.")},
    ).json()
    assert second["strategy"]["template"] == "标准翻译"
    assert (
        client.get(f"/projects/{second['id']}/config").json()["effective"]["pipeline"]["polish"]
        is False
    )
    templates = client.get("/strategies/templates").json()
    assert [t["name"] for t in templates if t["recommended"]] == ["标准翻译"]
    assert all(t["steps"]["polish"] is False for t in templates)
    assert client.put("/settings", json=payload(before)).status_code == 409


def test_in_use_models_and_secrets_cannot_be_saved(api):
    client, _ = api
    current = client.get("/settings").json()
    doc = current["effective"]
    doc["llm"]["models"]["fake/extra"] = {}
    saved = client.put("/settings", json=payload(current)).json()
    pid = new_project(api)
    client.put(
        f"/projects/{pid}/config",
        json={"yaml": "llm: {routes: {translation.body: {model: fake/extra}}}"},
    )
    del saved["effective"]["llm"]["models"]["fake/extra"]
    response = client.put("/settings", json=payload(saved))
    assert response.status_code == 422 and pid in response.text
    saved["effective"]["llm"]["providers"]["fake"]["api_key"] = "not-a-real-key"
    assert client.post("/settings/validate", json=payload(saved)).status_code == 422
    assert "api_key" not in client.get("/settings").json()["effective"]["llm"]["providers"]["fake"]


def test_concurrent_global_edits_do_not_overwrite_each_other(api):
    from concurrent.futures import ThreadPoolExecutor

    client, _ = api
    current = client.get("/settings").json()
    body = payload(current)
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(lambda _: client.put("/settings", json=body), range(2)))
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert client.get("/settings").json()["revision"] == 1


@pytest.mark.parametrize("document", ["[]", "false", "paths: {state_dir: /tmp/other}"])
def test_global_yaml_rejects_invalid_documents_and_server_paths(api, document):
    client, _ = api
    current = client.get("/settings").json()
    response = client.put("/settings", json=payload(current, yaml=document))
    assert response.status_code == 422
    assert client.get("/settings").json()["revision"] == 0


def test_project_save_reuses_the_registry_transaction_connection(api, pg_pool):
    client, _ = api
    pid = new_project(api)
    timeout = pg_pool.timeout
    pg_pool.resize(min_size=1, max_size=2)
    pg_pool.timeout = 0.2
    try:
        response = client.put(f"/projects/{pid}/config", json={"yaml": "pipeline: {polish: false}"})
        assert response.status_code == 200, response.text
    finally:
        pg_pool.timeout = timeout
        pg_pool.resize(min_size=1, max_size=8)
    assert must(dal.get_project(pid))["config"]["pipeline"]["polish"] is False


@pytest.mark.parametrize("reuse_id", [False, True])
def test_renaming_updates_projects_atomically_and_preserves_queued_snapshots(api, reuse_id):
    client, _ = api
    current = client.get("/settings").json()
    pid = new_project(api)
    old = current["effective"]["llm"]["routes"]["translation.body"]["model"]
    current["effective"]["llm"]["models"]["fake/editor"] = {}
    current = client.put("/settings", json=payload(current)).json()
    project_config = {
        "llm": {
            "routes": {
                "translation.body": {"model": old},
                "translation.title": {
                    "model": "fake/editor",
                    "fallbacks": [old],
                },
            },
        },
        "pipeline": {"polish": False},
    }
    assert (
        client.put(f"/projects/{pid}/config", json={"yaml": json.dumps(project_config)}).status_code
        == 200
    )
    saved_project = deepcopy(must(dal.get_project(pid))["config"])
    job_id = dal.create_job(
        pid,
        "translation",
        "before-rename",
        run_id="before-rename",
        config_snapshot=current["effective"],
    )
    frozen = deepcopy(must(dal.get_job(job_id))["params"])
    llm = current["effective"]["llm"]
    llm["preset"] = None
    new = "renamed_provider/new-model"
    llm["providers"]["renamed_provider"] = deepcopy(llm["providers"]["fake"])
    llm["models"][new] = llm["models"].pop(old)
    current["effective"]["llm"] = rename_model_references(llm, {old: new})
    if reuse_id:
        # Existing selections follow the rename even when a new profile reuses the vacated ID.
        current["effective"]["llm"]["models"][old] = {"max_output_tokens": 8192}
    body = payload(current, model_renames={old: new})
    assert client.post("/settings/validate", json=body).status_code == 200
    assert must(dal.get_project(pid))["config"] == saved_project
    assert client.put("/settings", json=body).status_code == 200
    updated = must(dal.get_project(pid))["config"]
    assert updated["pipeline"] == saved_project["pipeline"]
    assert updated["llm"]["routes"]["translation.body"] == {
        "model": new,
        "fallbacks": [],
        "thinking": None,
    }
    assert updated["llm"]["routes"]["translation.title"]["fallbacks"] == [new]
    assert must(dal.get_job(job_id))["params"] == frozen
    effective = client.get(f"/projects/{pid}/config").json()
    assert effective["registered_models"][new]["provider"] == "renamed_provider"
    assert client.put("/settings", json=body).status_code == 409


def test_invalid_rename_does_not_change_registry_or_project_references(api):
    client, _ = api
    pid = new_project(api)
    before = client.get("/settings").json()
    response = client.put("/settings", json=payload(before, model_renames={"missing": "other"}))
    assert response.status_code == 422
    assert client.get("/settings").json() == before
    assert must(dal.get_project(pid))["config"] == {}


def test_unused_registrations_can_be_deleted_and_defaults_are_only_a_preview(api):
    client, _ = api
    defaults = client.get("/settings/defaults").json()
    current = deepcopy(defaults)
    llm = current["effective"]["llm"]
    llm["providers"]["unused"] = {"kind": "fake"}
    llm["models"]["unused/unused"] = {}
    current["effective"]["pipeline"]["polish"] = False
    saved = client.put("/settings", json=payload(current)).json()
    assert client.get("/settings/defaults").json() == defaults
    assert client.get("/settings").json() == saved
    # Loading defaults must not save them until the caller explicitly submits them.
    reset = client.put("/settings", json=payload(defaults, revision=saved["revision"]))
    assert reset.status_code == 200, reset.text
    assert reset.json()["effective"] == defaults["effective"]


def test_project_reset_uses_global_defaults_and_preserves_language(api):
    client, _ = api
    pid = new_project(api, source="ja", target="en")
    client.put(f"/projects/{pid}/config", json={"yaml": "pipeline: {polish: false}"})
    before = deepcopy(must(dal.get_project(pid))["config"])
    preview = client.get(f"/projects/{pid}/config/defaults").json()
    assert preview["effective"]["language"] == {"source": "ja", "target": "en"}
    assert preview["effective"]["pipeline"]["polish"] is True
    assert must(dal.get_project(pid))["config"] == before
    saved = client.put(f"/projects/{pid}/config", json={"yaml": preview["yaml"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["effective"] == preview["effective"]
