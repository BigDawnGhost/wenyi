"""Install the bundled editor skill without network access or implicit home writes."""

from importlib.resources import files
from pathlib import Path

import typer


def _skill_files() -> dict[Path, bytes]:
    resource = files("wenyi_cli")
    if not resource.joinpath("SKILL.md").is_file():
        resource = Path(__file__).resolve().parents[4] / ".agents/skills/wenyi-editor"
    references = {
        Path("references") / entry.name: entry.read_bytes()
        for entry in resource.joinpath("references").iterdir()
        if entry.is_file() and entry.name.endswith(".md")
    }
    if not references:
        raise FileNotFoundError("Missing wenyi-editor references")
    # Install the entry point only after its supporting files are in place.
    return {**references, Path("SKILL.md"): resource.joinpath("SKILL.md").read_bytes()}


def register_skill_commands(app: typer.Typer) -> None:
    group = typer.Typer(add_completion=False, no_args_is_help=True, help="External agent tools.")
    app.add_typer(group, name="skill")

    @group.command("install")
    def install(into: Path = typer.Option(..., help="Agent skills directory")) -> None:
        """Install wenyi-editor into the specified directory without overwriting local edits."""
        target = into / "wenyi-editor"
        try:
            pending = {}
            for name, data in _skill_files().items():
                path = target / name
                if path.resolve() != into.resolve() / "wenyi-editor" / name:
                    raise OSError(f"Refusing a linked skill path: {path}")
                if not path.exists():
                    pending[path] = data
                elif not path.is_file() or path.read_bytes() != data:
                    raise FileExistsError(f"Local file differs: {path}. Choose another directory.")
            if not pending:
                typer.echo(f"Already installed: {target / 'SKILL.md'}")
                return
            for path, data in pending.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as handle:
                    handle.write(data)
        except OSError as error:
            typer.echo(f"Cannot install skill: {error}", err=True)
            raise typer.Exit(1) from None
        typer.echo(f"Installed: {target / 'SKILL.md'}")
