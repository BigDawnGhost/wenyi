"""Choose models in Python: a name, a name with settings, or your own provider."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import KW_ONLY, dataclass, field
from typing import Any, TypeAlias

from ..errors import MissingKeyError
from .base import LLMClient
from .configuration import LLMConfig, ProviderConfig
from .operations import OPERATIONS
from .providers.function import FunctionProvider, ProviderFunction, Reply
from .registry import FUNCTION_PROVIDER, provider_spec
from .router import RoutedLLMClient
from .transport import ProviderAdapter

__all__ = ["Model", "ModelLike", "Reply", "as_client", "connect_models"]


@dataclass(frozen=True)
class Model:
    """A model with settings. Where the defaults are fine, its name alone does the same.

    ``name`` is a provider such as ``"deepseek"``, which then uses its preset model, or a
    provider and a model: ``"gemini/gemini-2.5-pro"``, ``"ollama/qwen3:14b"``.

    ``call`` makes it a provider of your own. ``call(messages, model)`` receives chat messages
    and the part of ``name`` after the slash, and returns the reply as text or as a Reply. It
    runs in several threads if you use concurrency. Temporary failures are repeated: let the
    exception of your HTTP library pass, or raise ``ConnectionError``.

    ``api_key`` defaults to the provider's environment variable. ``timeout`` is in seconds.
    ``stream=True`` receives replies piece by piece, for gateways that cut off long waits.
    ``thinking`` is ``"off"`` or an effort such as ``"low"`` or ``"high"``; what exists depends
    on the provider. ``options`` are sent along with every request, such as
    ``{"temperature": 0.3}``. ``fallback`` answers when this model keeps failing.
    """

    name: str
    _: KW_ONLY
    call: ProviderFunction | None = None
    api_key: str | None = field(default=None, repr=False)
    base_url: str | None = None
    timeout: float | None = None
    max_retries: int | None = None
    max_concurrency: int | None = None
    stream: bool | None = None
    thinking: str | None = None
    options: Mapping[str, Any] = field(default_factory=dict)
    fallback: Model | str | None = None

    def __post_init__(self) -> None:
        if self.api_key is not None and not self.api_key.strip():
            raise ValueError(f"The api_key for {self.name!r} is empty")
        if self.call is not None:
            unused = [
                name
                for name in ("api_key", "base_url", "timeout", "stream", "thinking", "options")
                if getattr(self, name) not in (None, {})
            ]
            if unused:
                raise ValueError(
                    f"{', '.join(unused)} has no effect on a provider of your own: "
                    "use it inside the function"
                )


ModelLike: TypeAlias = "str | Model | LLMClient"


def as_client(model: ModelLike) -> LLMClient:
    """Accept a name, a Model or an existing client wherever a model is needed."""
    return model if isinstance(model, LLMClient) else connect_models(model)


def connect_models(
    default: str | Model, operations: Mapping[str, str | Model] | None = None
) -> RoutedLLMClient:
    """Return one client that sends every operation to its model and reports missing keys."""
    chosen = operations or {}
    connections = _Connections()
    routes = {}
    for operation, spec in OPERATIONS.items():
        models = connections.chain(chosen.get(operation, default))
        # A conversation about evidence must be finished by the model that started it.
        fallbacks = [] if spec.resumable_conversation else models[1:]
        routes[operation] = {"model": models[0], "fallbacks": fallbacks}
    config = LLMConfig.model_validate(
        {"providers": connections.providers, "models": connections.models, "routes": routes}
    )
    client = RoutedLLMClient(
        config,
        credentials=connections.credentials(),
        adapters=connections.adapters(config.providers),
        custom_steps_like="translation.body",
        uniform_errors=True,
    )
    # Report a missing key now, not after the document has been parsed and batched.
    client.validate_credentials()
    return client


class _Connections:
    """Give every distinct combination of provider and settings one named connection."""

    def __init__(self) -> None:
        self.providers: dict[str, dict[str, Any]] = {}
        self.models: dict[str, dict[str, Any]] = {}
        self._owners: dict[str, Model] = {}

    def chain(self, model: str | Model) -> list[str]:
        """Return the references of a model and its fallbacks, in order."""
        references: list[str] = []
        current: str | Model | None = model
        while current is not None:
            current = Model(current) if isinstance(current, str) else current
            reference = self._add(current)
            if reference not in references:
                references.append(reference)
            current = current.fallback
        return references

    def _add(self, model: Model) -> str:
        provider, _, name = model.name.partition("/")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", provider):
            raise ValueError(
                f"Unknown model {model.name!r}: write 'provider' or 'provider/model', where the "
                "provider consists of letters, digits, '-' and '_'"
            )
        options: dict[str, Any] = {}
        settings: dict[str, Any] = {"kind": provider}
        for key in ("base_url", "timeout", "max_retries", "max_concurrency", "stream"):
            if (value := getattr(model, key)) is not None:
                settings[key] = value
        if model.call is not None:
            settings["kind"], name = FUNCTION_PROVIDER.kind, name or provider
        else:
            if not name:
                name, options = _preset(provider)
            options = _options(model, name, settings, options)
        number, connection = 1, provider
        while not self._fits(connection, model, settings, f"{connection}/{name}", options):
            number += 1
            connection = f"{provider}-{number}"
        self.providers[connection] = settings
        self.models[f"{connection}/{name}"] = {"options": options}
        self._owners.setdefault(connection, model)
        return f"{connection}/{name}"

    def _fits(
        self,
        connection: str,
        model: Model,
        settings: dict[str, Any],
        reference: str,
        options: dict[str, Any],
    ) -> bool:
        if connection not in self.providers:
            return True
        owner = self._owners[connection]
        return (
            self.providers[connection] == settings
            and (owner.call, owner.api_key) == (model.call, model.api_key)
            and self.models.get(reference, {"options": options}) == {"options": options}
        )

    def credentials(self) -> dict[str, str | None] | None:
        """Return all keys if any was passed; otherwise adapters read their own variable."""
        if not any(model.api_key for model in self._owners.values()):
            return None
        keys = {}
        for connection, model in self._owners.items():
            variable = (
                provider_spec(self.providers[connection]["kind"]).adapter_type().default_api_key_env
            )
            keys[connection] = model.api_key or (os.environ.get(variable) if variable else None)
            if variable and not keys[connection]:
                raise MissingKeyError(
                    f"Environment variable {variable} ({connection} API key) is not set"
                )
        return keys

    def adapters(self, providers: Mapping[str, ProviderConfig]) -> dict[str, ProviderAdapter]:
        return {
            connection: FunctionProvider(providers[connection], model.call)
            for connection, model in self._owners.items()
            if model.call is not None
        }


def _options(
    model: Model, name: str, settings: dict[str, Any], preset: dict[str, Any]
) -> dict[str, Any]:
    """Sort options into those the adapter knows and those the provider receives unchanged."""
    spec = provider_spec(settings["kind"])
    adapter, known = spec.adapter_type(), spec.options_type().model_fields
    options = dict(preset)
    sent: dict[str, Any] = {}
    for key, value in model.options.items():
        if key in adapter.connection_options.model_fields:
            settings[key] = value
        else:
            (options if key in known else sent)[key] = value
    if sent:
        # Adapters have their own name for the fields they pass on.
        [passed_on] = {"extra_body", "request_overrides"} & known.keys()
        options[passed_on] = {**options.get(passed_on, {}), **sent}
    if model.thinking is not None:
        control = adapter.route_thinking(ProviderConfig.model_validate(settings), name)
        choices = control.choices(options) if control is not None else ()
        if control is None or model.thinking not in choices:
            raise ValueError(
                f"{model.name!r} does not support thinking={model.thinking!r}; "
                + (f"use {', '.join(choices)}" if choices else "set it in options")
            )
        options = control.apply(options, model.thinking)
    return options


def _preset(provider: str) -> tuple[str, dict[str, Any]]:
    spec = provider_spec(provider)
    try:
        models = spec.preset()["models"]
    except ValueError:
        raise ValueError(
            f"Provider {provider!r} has no default model: write '{provider}/model-name'"
        ) from None
    [(reference, settings)] = models.items()
    return reference.partition("/")[2], settings["options"]
