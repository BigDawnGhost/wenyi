"""Generic Messages-compatible gateway endpoint."""

from __future__ import annotations

from .anthropic import AnthropicClient


class AnthropicCompatibleClient(AnthropicClient):
    """Use the native Messages body against an explicit compatible gateway."""

    default_base_url = None
    default_api_key_env = None
    requires_api_key = False
