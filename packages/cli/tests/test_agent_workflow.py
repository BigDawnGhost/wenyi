"""Supervise the official workflow in the CLI; customize content through the SDK."""

import json
import re
import sys
from pathlib import Path

import pytest
import wenyi_core as wy
from typer.testing import CliRunner
from wenyi_cli.cli import app


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("book.txt").write_text("Ada and Ben.", encoding="utf-8")
    Path("config.yaml").write_text(
        "language: {source: en, target: zh}\nllm: {preset: fake}\n"
        "pipeline: {book_understanding: false}\n",
        encoding="utf-8",
    )
    return "book.txt"


def cli(*args):
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    return result.stdout


def test_cli_supervision_and_sdk_publication(source):
    env = json.loads(cli("info", "--json"))
    assert env["python_executable"] == sys.executable and env["core_version"]
    for group in ("epub", "workspace", "capabilities"):
        assert CliRunner().invoke(app, [group, "--help"]).exit_code != 0
    parsed = json.loads(cli("parse", source, "--json"))
    assert parsed["chapters"][0]["paragraphs"] == 1
    assert parsed["chapters"][0]["characters"] == len("Ada and Ben.")
    with pytest.raises(ValueError, match="No initialized"):
        wy.BookWorkspace.create(source, name="Early")
    cli("prepare", source)
    status = json.loads(cli("status", source, "--json"))
    assert status["source_sha256"] == parsed["source_sha256"]
    assert status["chapters"][0]["status"] == "pending"
    assert "usage" in json.loads(cli("inspect-run", source, "--json"))
    book = wy.BookWorkspace.create(source, name="Trial")
    editor = book.editor()
    change = editor.edit()
    change.update(next(editor.search("Ada")).unit, target="艾达和本。")
    change.update(next(u for u in editor.units if u.group == "titles"), target="开篇")
    edits = book.edit(change)
    edits.glossary.add("Ada", "艾达", type="person")
    revised = edits.commit()
    mono, paired = revised.export("sample.txt", bilingual=True)
    assert "艾达和本。" in mono.read_text(encoding="utf-8")
    assert "Ada and Ben." in paired.read_text(encoding="utf-8")
    assert "艾达和本。" not in book.export("sample.txt")[0].read_text(encoding="utf-8")
    assert not wy.BookWorkspace.create(source, name="Official").glossary
    with pytest.raises(ValueError, match="nonempty"):
        revised.publish(only=[])
    preview = revised.publish()
    assert preview["approval"]
    with pytest.raises(ValueError, match="not approved"):
        revised.publish(confirm="wrong")
    receipt = revised.publish(confirm=preview["approval"])
    assert not revised.publish()["changes"]
    cli("assemble", source, "--format", "txt", "--out", "official.txt")
    assert "艾达和本。" in Path("official.txt").read_text(encoding="utf-8")
    undo = revised.undo(receipt["publication"])
    revised.undo(receipt["publication"], confirm=undo["approval"])
    assert len(revised.publications()) == 2
    assert revised.publish()["changes"] == preview["changes"]
    assert not wy.BookWorkspace.recover(source)["recovered"]


def test_private_model_run_retries_without_duplicating_usage(source, monkeypatch):
    from wenyi_core.editing import Workspaces
    from wenyi_core.llm.providers.fake import FakeProvider

    def respond(self, messages, model, *, json_mode, context):
        if context.operation == "translation.body":
            return '["艾达和本。"]'
        if context.operation == "translation.title":
            return '["标题"]'
        if context.operation == "review.scan":
            return '{"issues":[],"reviewed_segments":1,"complete":true}'
        return "[]" if json_mode else ""

    monkeypatch.setattr(FakeProvider, "_request", respond)
    cli("prepare", source)
    book = wy.BookWorkspace.create(source, name="Trial")
    with pytest.raises(ValueError, match="allow_model"):
        book.run("translate")
    with monkeypatch.context() as patch:

        def interrupt(*args, **kwargs):
            raise OSError("Stopped before revision commit")

        patch.setattr(Workspaces, "save_run", interrupt)
        with pytest.raises(OSError, match="Stopped"):
            book.run("translate", allow_model=True)
    attempt = book.runs()[0]
    assert attempt["revision"] is None
    translated = book.run("translate", allow_model=True)
    assert translated.report()["run"] == attempt["run"]
    assert translated.report()["usage"] == attempt["usage"]
    assert next(translated.editor().search("Ada")).unit.target is not None
    reviewed = translated.run("review", allow_model=True, autofix=True)
    assert reviewed.revision == 2 and reviewed.report()["review"]
    official = wy.BookWorkspace.create(source, name="Unchanged")
    assert next(official.editor().search("Ada")).unit.target is None
    assert {row["revision"] for row in reviewed.restore(0).runs()} == {1, 2}


def test_installed_skill_is_complete_and_never_overwrites(source):
    args = ["skill", "install", "--into", "tools"]
    cli(*args)
    path = Path("tools/wenyi-editor/SKILL.md")
    root = Path(__file__).resolve().parents[3] / ".agents/skills/wenyi-editor"
    assert path.read_bytes() == (root / "SKILL.md").read_bytes()
    references = sorted((root / "references").glob("*.md"))
    assert references
    for reference in references:
        name = reference.relative_to(root)
        assert name.as_posix() in path.read_text(encoding="utf-8")
        assert (path.parent / name).read_bytes() == reference.read_bytes()
    # The API reference is the page of the SDK documentation; no second copy is maintained.
    assert not (root / "references/api.md").exists()
    page = (path.parent / "references/api.md").read_text(encoding="utf-8")
    source_page = root.parents[2] / "docs/sdk/reference/editing.md"
    assert re.sub(r"\]\([^)]*\)", "", page) == re.sub(
        r"\]\([^)]*\)", "", source_page.read_text(encoding="utf-8")
    )
    # Every link in the installed files opens: beside it, or on the web.
    for file in path.parent.rglob("*.md"):
        text = file.read_text(encoding="utf-8")
        for target in re.findall(r"\]\(([^)]*)\)", text):
            if target.startswith("https://"):
                assert (root.parents[2] / target.split("/blob/main/")[1].split("#")[0]).is_file()
                continue
            name, _, anchor = target.partition("#")
            linked = file.parent / name if name else file
            assert linked.is_file(), f"{file.name}: {target}"
            headings = re.findall(r"^#+ (.*)$", linked.read_text(encoding="utf-8"), re.M)
            assert not anchor or anchor in {h.lower().replace(" ", "-") for h in headings}
    cli(*args)
    customized = path.parent / references[-1].relative_to(root)
    customized.write_text("custom")
    path.unlink()
    assert CliRunner().invoke(app, args).exit_code == 1
    assert customized.read_text() == "custom" and not path.exists()


@pytest.mark.parametrize(
    "args", [("status", "book.txt"), ("inspect-run", "book.txt"), ("parse", "missing.txt")]
)
def test_reported_failures_keep_json_output_readable(source, args):
    people = CliRunner().invoke(app, args)
    machine = CliRunner().invoke(app, [*args, "--json"])
    assert people.exit_code == machine.exit_code == 1
    message = json.loads(machine.stdout)["error"]
    assert message and people.stdout.strip() == message
    assert message in machine.stderr


def test_skill_updates_replace_only_what_was_installed(source, monkeypatch):
    from wenyi_cli.commands import skill

    args = ["skill", "install", "--into", "tools"]
    root = Path("tools/wenyi-editor")
    current = skill._skill_files()
    entry, topic, removed = Path("SKILL.md"), Path("references/epub.md"), Path("references/old.md")
    release = {**current, topic: b"Earlier text", removed: b"Dropped later"}
    monkeypatch.setattr(skill, "_skill_files", lambda: release)
    cli(*args)
    monkeypatch.setattr(skill, "_skill_files", lambda: current)
    (root / removed).write_text("My notes")
    refused = CliRunner().invoke(app, args)
    assert refused.exit_code == 1 and "old.md" in refused.stderr
    assert (root / topic).read_bytes() == b"Earlier text"
    (root / removed).write_bytes(release[removed])
    assert "Updated" in cli(*args)
    assert (root / topic).read_bytes() == current[topic] and not (root / removed).exists()
    assert "Already installed" in cli(*args)
    # A receipt is only a hint about files inside the skill.
    outside = Path("outside.md").absolute()
    outside.write_bytes(b"")
    receipt = root / skill._RECEIPT
    digest = skill.sha256(b"").hexdigest()
    receipt.write_text(json.dumps({"files": {str(outside): digest}}))
    assert CliRunner().invoke(app, args).exit_code == 1 and outside.exists()
    receipt.unlink()
    (root / entry).write_text("custom")
    assert CliRunner().invoke(app, args).exit_code == 1
    assert (root / entry).read_text() == "custom"
