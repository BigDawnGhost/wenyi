"""Connection defaults for Xindu."""

from .openai_compatible import OpenAICompatibleClient

DEFAULT_BASE_URL = "https://xindu.xyz/v1"
DEFAULT_API_KEY_ENV = "XINDU_API_KEY"


class XinduClient(OpenAICompatibleClient):
    default_base_url = DEFAULT_BASE_URL
    default_api_key_env = DEFAULT_API_KEY_ENV
    requires_api_key = True
