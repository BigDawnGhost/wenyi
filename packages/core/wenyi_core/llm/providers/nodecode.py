"""Connection defaults for nodecode."""

from .openai_compatible import OpenAICompatibleClient

DEFAULT_BASE_URL = "https://api.nodecode.ai/v1"
DEFAULT_API_KEY_ENV = "NODECODE_API_KEY"


class NodecodeClient(OpenAICompatibleClient):
    default_base_url = DEFAULT_BASE_URL
    default_api_key_env = DEFAULT_API_KEY_ENV
    requires_api_key = True

    def list_models(self) -> list[str]:
        """Read ``GET /models`` and omit non-chat entries such as image generation."""
        return [
            str(item.id)
            for item in self._ensure_client().models.list()
            if item.id and getattr(item, "kind", None) in (None, "chat")
        ]
