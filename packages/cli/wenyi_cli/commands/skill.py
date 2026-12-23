"""Install the bundled editor skill without network access or implicit home writes."""

import json
import re
from hashlib import sha256
from importlib.resources import files
from pathlib import Path

import typer
from wenyi_core.files.publish import PublishError, publish_bytes

# What the last installation wrote, to tell an older release from a local edit.
_RECEIPT = Path(".wenyi-install.json")
# The SDK documentation owns this page; the skill carries it instead of repeating it.
_API = Path("references/api.md")
_API_PAGE = "docs/sdk/reference/editing.md"
_DOCS = "https://github.com/BigDawnGhost/wenyi/blob/main/docs/sdk"


def _skill_files() -> dict[Path, bytes]:
    resource = files("wenyi_cli")
    checkout = None
    if not resource.joinpath("SKILL.md").is_file():
        checkout = Path(__file__).resolve().parents[4]
        resource = checkout / ".agents/skills/wenyi-editor"
    references = {
        Path("references") / entry.name: entry.read_bytes()
        for entry in resource.joinpath("references").iterdir()
        if entry.is_file() and entry.name.endswith(".md")
    }
    if checkout is not None:
        references[_API] = (checkout / _API_PAGE).read_bytes()
    if _API not in references:
        raise FileNotFoundError("Missing wenyi-editor references")
    # Its neighbors in the documentation are not installed with it.
    page = references[_API].decode("utf-8")
    page = re.sub(r"\]\(\.\./(?=\w)", f"]({_DOCS}/", page)
    page = re.sub(r"\]\((?=[\w-]+\.md)", f"]({_DOCS}/reference/", page)
    references[_API] = page.encode("utf-8")
    # Install the entry point only after its supporting files are in place.
    return {**references, Path("SKILL.md"): resource.joinpath("SKILL.md").read_bytes()}


def _installed(path: Path) -> dict[str, str]:
    """Return the digests recorded by the last installation, or none if they are unreadable."""
    try:
        recorded = json.loads(path.read_text(encoding="utf-8"))["files"]
        return {str(name): str(digest) for name, digest in recorded.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def register_skill_commands(app: typer.Typer) -> None:
    group = typer.Typer(add_completion=False, no_args_is_help=True, help="External agent tools.")
    app.add_typer(group, name="skill")

    @group.command("install")
    def install(into: Path = typer.Option(..., help="Agent skills directory")) -> None:
        """Install or update wenyi-editor in a directory without overwriting local edits."""
        target = into / "wenyi-editor"
        root = into.resolve() / "wenyi-editor"
        try:
            bundled = _skill_files()
            recorded = _installed(target / _RECEIPT)
            obsolete = [Path(name) for name in recorded if Path(name) not in bundled]
            pending = {}
            removed = []
            edited = []
            for name in (*bundled, *obsolete, _RECEIPT):
                path = target / name
                if path.resolve() != root / name or not path.resolve().is_relative_to(root):
                    raise OSError(f"Refusing a linked skill path: {path}")
                if name == _RECEIPT:
                    continue
                data = bundled.get(name)
                current = path.read_bytes() if path.is_file() else None
                if current is None and path.exists():
                    edited.append(path)
                elif current == data:
                    continue
                elif current is not None and (
                    recorded.get(name.as_posix()) != sha256(current).hexdigest()
                ):
                    edited.append(path)
                elif data is None:
                    removed.append(path)
                else:
                    pending[path] = data
            if edited:
                raise FileExistsError(
                    f"Changed locally: {', '.join(map(str, edited))}. Nothing was written. Move "
                    "your changes elsewhere and delete these files, or choose another directory."
                )
            receipt = {
                "files": {name.as_posix(): sha256(d).hexdigest() for name, d in bundled.items()}
            }
            if not pending and not removed and recorded == receipt["files"]:
                typer.echo(f"Already installed: {target / 'SKILL.md'}")
                return
            for path, data in pending.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                publish_bytes(path, data)
            for path in removed:
                path.unlink()
            publish_bytes(target / _RECEIPT, json.dumps(receipt, indent=2).encode())
        except (OSError, PublishError) as error:
            typer.echo(f"Cannot install skill: {error}", err=True)
            raise typer.Exit(1) from None
        typer.echo(f"{'Updated' if recorded else 'Installed'}: {target / 'SKILL.md'}")
