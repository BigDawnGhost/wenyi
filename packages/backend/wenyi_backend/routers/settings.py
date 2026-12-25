"""Global model registration and default project configuration."""

from __future__ import annotations

import yaml
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError
from wenyi_core.llm.configuration import ModelConfig, ProviderConfig
from wenyi_core.llm.connectivity import probe_draft_connection
from wenyi_core.llm.models import list_connection_models
from wenyi_core.llm.registry import provider_spec

from ..config_documents import global_document
from ..context import current_context
from ..errors import CONNECTION_NOT_SAVED, INVALID_CONFIGURATION, ApiError
from ..global_settings import (
    GlobalSettings,
    load_settings,
    registered_models,
    registry_guard,
    save_settings,
    validate_settings,
)
from ..model_registry import project_registry_updates
from ..schemas import (
    DraftModelPingRequest,
    GlobalConfigInput,
    GlobalConfigOut,
    ModelListRequest,
    ModelListResult,
    ModelPingRequest,
    ModelPingResult,
)

router = APIRouter(prefix="/settings", tags=["settings"])


async def require_json(request: Request) -> None:
    """Reject bodies that a web page could send to a manually parsed route without preflight."""
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type != "application/json":
        raise HTTPException(415, "Content-Type must be application/json")


def response(value: GlobalSettings) -> dict:
    document = global_document(value.config)
    return {
        "yaml": yaml.safe_dump(document, allow_unicode=True, sort_keys=False),
        "effective": document,
        "default_template": value.default_template,
        "revision": value.revision,
        "registered_models": registered_models(value.config),
    }


@router.get("", response_model=GlobalConfigOut)
def get_settings() -> dict:
    return response(load_settings())


@router.get("/defaults", response_model=GlobalConfigOut)
def default_settings() -> dict:
    return response(GlobalSettings(current_context().settings_store.defaults()))


@router.post("/validate", response_model=GlobalConfigOut)
def validate(body: GlobalConfigInput) -> dict:
    try:
        config = validate_settings(body.yaml, body.default_template)
        with registry_guard() as conn:
            project_registry_updates(
                conn, load_settings(connection=conn).config, config, body.model_renames
            )
        return response(GlobalSettings(config, body.default_template, body.revision))
    except (ValueError, yaml.YAMLError) as error:
        raise HTTPException(422, str(error)) from error


@router.put("", response_model=GlobalConfigOut)
def save(body: GlobalConfigInput) -> dict:
    try:
        return response(
            save_settings(
                body.yaml,
                body.default_template,
                body.revision,
                model_renames=body.model_renames,
                provider_renames=body.provider_renames,
            )
        )
    except (ValueError, yaml.YAMLError) as error:
        raise HTTPException(422, str(error)) from error


@router.post("/models/ping", response_model=list[ModelPingResult])
def ping_models(body: ModelPingRequest) -> list[dict]:
    """Send one short live request per saved model profile; this uses provider tokens."""
    try:
        config = load_settings().config
        profiles = None
        if body.connection is not None:
            if body.connection not in config.llm.providers:
                raise ValueError("Unknown provider connection")
            profiles = [
                ref for ref in config.llm.models if ref.partition("/")[0] == body.connection
            ]
        client = current_context().build_client(config)
        results = client.probe_profiles(profiles, timeout=body.timeout)
    except (ValueError, RuntimeError) as error:
        raise HTTPException(422, str(error)) from error
    return [result.describe() for result in results]


@router.post(
    "/models/ping/draft",
    response_model=list[ModelPingResult],
    dependencies=[Depends(require_json)],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": DraftModelPingRequest.model_json_schema()}},
        }
    },
)
async def ping_draft(request: Request) -> list[dict]:
    """Test the current editor draft without updating the registry or credential store."""
    try:
        body = DraftModelPingRequest.model_validate(await request.json())
    except (ValueError, TypeError):
        raise ApiError(INVALID_CONFIGURATION, 422, "Invalid draft model test request") from None
    return await run_in_threadpool(_ping_draft, body)


def _ping_draft(body: DraftModelPingRequest) -> list[dict]:
    try:
        provider = ProviderConfig.model_validate(body.provider)
        models = {name: ModelConfig.model_validate(raw) for name, raw in body.models.items()}
    except ValidationError:
        raise ApiError(INVALID_CONFIGURATION, 422, "Invalid draft connection or model") from None
    resolve = current_context().connection_credential
    credentials = None
    if resolve is None:
        if body.api_key is not None:
            raise ApiError(INVALID_CONFIGURATION, 422, "Use a server environment variable")
        try:
            _require_saved_destination(provider)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
    else:
        typed = body.api_key.get_secret_value().strip() if body.api_key is not None else None
        # Clearing a stored key previews environment mode without changing the vault.
        credential = typed or resolve(body.connection if typed is None else None, provider)
        credentials = {body.draft_id: credential}
    try:
        results = probe_draft_connection(
            body.draft_id, provider, models, credentials=credentials, timeout=body.timeout
        )
    except (ValueError, RuntimeError):
        raise ApiError(INVALID_CONFIGURATION, 422, "Invalid draft connection or model") from None
    return [result.describe() for result in results]


@router.post(
    "/models/list",
    response_model=ModelListResult,
    dependencies=[Depends(require_json)],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": ModelListRequest.model_json_schema()}},
        }
    },
)
async def list_models(request: Request) -> dict:
    """List a connection's model names; the connection may be an unsaved draft."""
    # Parse manually so default validation responses never echo a typed key.
    try:
        body = ModelListRequest.model_validate(await request.json())
    except Exception:
        raise ApiError(INVALID_CONFIGURATION, 422, "Invalid model list request") from None
    return await run_in_threadpool(_list_models, body)


def _list_models(body: ModelListRequest) -> dict:
    try:
        provider = ProviderConfig.model_validate(body.provider)
        # Unknown kinds and adapter-owned fields fail here, before any request.
        provider_spec(provider.kind).validate_connection(provider)
        typed = body.api_key.get_secret_value().strip() if body.api_key else ""
        resolve = current_context().connection_credential
        if typed:
            credential, injected = typed, True
        elif resolve is not None:
            credential = resolve(body.connection, provider)
            injected = True
        else:
            # Web reads the environment named by the connection, like real requests do.
            _require_saved_destination(provider)
            credential, injected = None, False
        result = list_connection_models(
            provider, credential=credential, use_credential=injected, timeout=body.timeout
        )
    except ValidationError:
        raise ApiError(INVALID_CONFIGURATION, 422, "Invalid connection settings") from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    return result.describe()


def _require_saved_destination(provider: ProviderConfig) -> None:
    """Refuse to send a server key anywhere the saved configuration would not send it.

    The caller writes the draft, but the key belongs to the server. Only the provider's own
    default address, or an address saved together with the same variable, may receive it.
    """
    name, endpoint = _key_destination(provider)
    if name is None:
        return
    saved = [_key_destination(item) for item in load_settings().config.llm.providers.values()]
    if (name, endpoint) in saved:
        return
    default_name, default_endpoint = _key_destination(ProviderConfig(kind=provider.kind))
    known = name == default_name or name in {saved_name for saved_name, _ in saved}
    if not known or endpoint != default_endpoint:
        raise ApiError(
            CONNECTION_NOT_SAVED, 422, f"Save the connection before sending {name} to its address"
        )


def _key_destination(connection: ProviderConfig) -> tuple[str | None, str | None]:
    """Return the environment variable a connection reads and the address that receives it."""
    adapter = provider_spec(connection.kind).adapter_type()
    endpoint = connection.base_url or adapter.default_base_url
    return (
        connection.api_key_env or adapter.default_api_key_env,
        endpoint.rstrip("/") if endpoint else None,
    )
