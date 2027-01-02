"""Let a caller's own function answer requests, with the retries and limits of every provider."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeAlias

from pydantic import BaseModel, ConfigDict

from ..base import Messages
from ..configuration import ProviderConfig
from ..retrying import EmptyResponseError, error_status_code
from ..transport import ProviderAdapter, RequestContext, ResolvedModel
from ..usage import UsageSample

# HTTP libraries define their own classes for a lost connection; their names are conventional.
_CONNECTION_FAILURES = {"ConnectionError", "Timeout", "URLError"}


@dataclass(frozen=True)
class Reply:
    """What your own provider may return instead of plain text, so that tokens are counted."""

    text: str
    input_tokens: int = 0
    output_tokens: int = 0


ProviderFunction: TypeAlias = Callable[[Messages, str], "str | Reply"]


class FunctionOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class FunctionProvider(ProviderAdapter):
    requires_base_url = False
    runs_callers_code = True

    def __init__(
        self,
        cfg: ProviderConfig,
        function: ProviderFunction | None = None,
        *,
        credentials: tuple[str | None] | None = None,
    ) -> None:
        super().__init__(cfg, credentials=credentials)
        self._function = function

    def validate_credentials(self) -> None:
        if self._function is None:
            raise RuntimeError("This provider needs a Python function: wy.Model(name, call=...)")

    def _request(
        self, messages: Messages, model: ResolvedModel, *, json_mode: bool, context: RequestContext
    ) -> str:
        assert self._function is not None
        try:
            answer = self._function([dict(message) for message in messages], model.model)
        except Exception as error:
            names = {base.__name__ for base in type(error).__mro__}
            if names & _CONNECTION_FAILURES and error_status_code(error) is None:
                raise ConnectionError(str(error)) from error
            raise
        reply = answer if isinstance(answer, Reply) else Reply(answer)
        if not isinstance(reply.text, str):
            raise TypeError(
                f"A provider function returns text or wy.Reply, not {type(reply.text).__name__}"
            )
        used = reply.input_tokens + reply.output_tokens
        context.record_usage(UsageSample(reply.input_tokens, reply.output_tokens, used))
        if not reply.text.strip():
            raise EmptyResponseError("The provider function returned an empty text")
        return reply.text
