"""Configuration and preflight policy scoped to one Click invocation."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from io import StringIO
from pathlib import Path

import typer
import yaml
from rich.console import Console
from rich.markup import escape
from typer.main import get_current_context
from wenyi_core.config import Config
from wenyi_core.config_rebuild import load_rebuilt_config
from wenyi_core.errors import WenyiError
from wenyi_core.i18n.genres import DEFAULT_GENRE

from ..env_file import env_file, load_env_file


@dataclass
class CommandContext:
    config_path: str
    skip_api_check: bool
    console: Console
    prompt_genre: str = DEFAULT_GENRE

    def load_config(self) -> Config:
        """Load this invocation's config and apply its non-persisted translation style."""
        try:
            config = load_rebuilt_config(self.config_path, on_rebuilt=self.report_rebuilt)
            config.set_prompt_genre(self.prompt_genre)
            load_env_file(config, self.config_path)
            return config
        except (OSError, ValueError, yaml.YAMLError, WenyiError) as error:
            self.console.print(f"[red]Configuration error: {error}[/]")
            raise typer.Exit(1) from None

    def report_rebuilt(self, discarded: tuple[str, ...], backup: Path) -> None:
        """Name the discarded settings on stderr; stdout may carry a command's JSON."""
        typer.echo(
            f"Updated {self.config_path}: discarded unsupported settings: {', '.join(discarded)}. "
            f"Current defaults apply. Backup: {backup}",
            err=True,
        )

    def credential_error(self, error: Exception) -> str:
        """Say what is wrong with the credentials and, for a missing key, where it may go."""
        hint = (
            f". Set it, or add it to {escape(str(env_file(self.config_path)))}"
            if isinstance(error, RuntimeError)
            else ""
        )
        return f"[red]Error: {error}{hint}[/]"

    def validate_api_configuration(self, config: Config, workflow: str) -> None:
        """Validate only the connections reachable after command-line overrides."""
        from wenyi_core.llm.factory import build_client
        from wenyi_core.llm.operations import configured_operations

        if not self.skip_api_check:
            try:
                build_client(config).validate_credentials(configured_operations(config, workflow))
            except (ValueError, RuntimeError) as error:
                self.console.print(self.credential_error(error))
                raise typer.Exit(1) from None


ContextAccessor = Callable[[], CommandContext]


def machine_readable(context: ContextAccessor) -> Callable[[Callable], Callable]:
    """Keep the stdout of a command with ``as_json`` a single JSON document.

    A failure the command reports becomes ``{"error": ...}`` there. The messages for people
    go to stderr instead, and exit codes stay the same.
    """

    def decorate(command: Callable) -> Callable:
        @wraps(command)
        def run(*args, **kwargs):
            if not kwargs.get("as_json"):
                return command(*args, **kwargs)
            invocation = context()
            console, messages = invocation.console, StringIO()
            invocation.console = Console(file=messages, no_color=True, soft_wrap=True)
            try:
                return command(*args, **kwargs)
            except typer.Exit as stop:
                if stop.exit_code:
                    text = messages.getvalue().strip().removeprefix("Error: ")
                    typer.echo(json.dumps({"error": text}, ensure_ascii=False))
                raise
            finally:
                invocation.console = console
                if text := messages.getvalue().strip():
                    typer.echo(text, err=True)

        return run

    return decorate


def current_context() -> CommandContext:
    """Return the root invocation data, including during eager option callbacks."""
    context = get_current_context().find_root().obj
    if not isinstance(context, CommandContext):
        raise RuntimeError("The CLI invocation has no CommandContext")
    return context
