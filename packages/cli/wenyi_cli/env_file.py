"""Read API keys from a ``.env`` file beside the configuration."""

import os
from pathlib import Path

from dotenv import dotenv_values
from wenyi_core.config import Config


def env_file(config_path: str) -> Path:
    """Return where the keys for this configuration may be stored."""
    return Path(config_path).absolute().parent / ".env"


def key_names(config: Config) -> set[str]:
    """Name the variables from which this configuration takes its keys."""
    # Imported here so that commands without a .env file do not pay for the adapters.
    from wenyi_core.llm.registry import provider_spec

    names = {"MINERU_API_KEY"}
    for provider in config.llm.providers.values():
        name = (
            provider.api_key_env or provider_spec(provider.kind).adapter_type().default_api_key_env
        )
        if name:
            names.add(name)
        if provider.kind == "gemini":
            names.add("GOOGLE_API_KEY")
    return names


def load_env_file(config: Config, config_path: str) -> None:
    """Fill in keys that the environment lacks. Other entries of the file are ignored."""
    path = env_file(config_path)
    if not path.is_file():
        return
    try:
        # Windows editors may start a file with a byte order mark.
        values = dotenv_values(path, interpolate=False, encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{path} is not UTF-8 text; save it again as UTF-8") from None
    for name in key_names(config):
        value = (values.get(name) or "").strip()
        if value and not os.environ.get(name, "").strip():
            os.environ[name] = value
