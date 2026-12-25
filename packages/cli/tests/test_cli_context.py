"""Invocation isolation and the installed console entry point."""

import json
from importlib.metadata import distribution
from io import StringIO

import pytest
import typer
from rich.console import Console
from typer.testing import CliRunner
from wenyi_cli.cli import create_app, main
from wenyi_cli.commands.context import current_context
from wenyi_core.files.publish import PublishError


def test_help_paths_and_overrides_do_not_leak_between_invocations(tmp_path, monkeypatch):
    first_path = tmp_path / "first.yaml"
    second_path = tmp_path / "second.yaml"
    for path, target in [(first_path, "zh"), (second_path, "fr")]:
        path.write_text(
            f"llm:\n  preset: fake\nlanguage:\n  target: {target}\npipeline:\n  polish: true\n",
            encoding="utf-8",
        )
    console = Console(file=StringIO())
    app = create_app(console=console)
    observed = []
    credential_checks = []

    class Client:
        def validate_credentials(self, operations):
            credential_checks.append(tuple(operations))

    monkeypatch.setattr("wenyi_core.llm.factory.build_client", lambda config: Client())

    @app.command()
    def probe(ctx: typer.Context, polish: bool = typer.Option(True, "--polish/--no-polish")):
        invocation = current_context()
        assert invocation is ctx.find_root().obj
        assert invocation.console is console
        config = invocation.load_config()
        if not polish:
            config.pipeline.polish = False
        invocation.validate_api_configuration(config, "translate")
        observed.append((invocation, config.target_lang, config.pipeline.polish))

    runner = CliRunner()
    help_result = runner.invoke(app, ["-c", str(first_path), "probe", "--help"])
    first = runner.invoke(app, ["-c", str(first_path), "probe", "--no-polish"])
    second = runner.invoke(app, ["--config=" + str(second_path), "probe"])
    assert [r.exit_code for r in (help_result, first, second)] == [0, 0, 0]
    assert [
        (c.config_path, c.skip_api_check, language, polish) for c, language, polish in observed
    ] == [
        (str(first_path), False, "zh", False),
        (str(second_path), False, "fr", True),
    ]
    assert observed[0][0] is not observed[1][0]
    assert len(credential_checks) == 2
    with pytest.raises(RuntimeError):
        current_context()


def test_installed_entry_point_runs_real_bootstrap_before_help(tmp_path, monkeypatch, capsys):
    entries = {
        entry.name: entry
        for entry in distribution("wenyi-cli").entry_points
        if entry.group == "console_scripts"
    }
    assert set(entries) == {"wenyi"}
    entry = entries["wenyi"]
    assert entry.value == "wenyi_cli.main:main"
    assert entry.load() is main
    config_path = tmp_path / "entry.yaml"
    monkeypatch.setattr("sys.argv", ["wenyi", "--config", str(config_path), "--help"])
    with pytest.raises(SystemExit) as exit_info:
        entry.load()()
    assert exit_info.value.code == 1
    assert "config file not found" in capsys.readouterr().err
    assert not config_path.exists()

    config_path.write_text("language: {source: en, target: zh}\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exit_info:
        entry.load()()
    assert exit_info.value.code == 0
    assert "translate" in capsys.readouterr().out


def test_unknown_target_language_stops_the_command_and_keeps_the_file(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("llm: {preset: fake}\nlanguage: {target: xx}\n", encoding="utf-8")
    original = path.read_bytes()
    result = CliRunner().invoke(create_app(), ["-c", str(path), "language-policy"])
    assert result.exit_code == 1
    assert "Configuration error: Unsupported target language: 'xx'" in result.output
    assert path.read_bytes() == original
    assert not list(tmp_path.glob("*.backup-*"))


def test_discarded_settings_are_named_on_stderr_without_touching_json_output(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(
        "llm: {preset: fake}\nlanguage: {target: th, old: 1}\nhonorific: {strategy: drop}\n",
        encoding="utf-8",
    )
    arguments = ["-c", str(path), "language-policy"]
    first = CliRunner().invoke(create_app(), arguments)
    second = CliRunner().invoke(create_app(), arguments)
    assert first.exit_code == second.exit_code == 0
    assert json.loads(first.stdout) == json.loads(second.stdout)
    (backup,) = tmp_path.glob("config.yaml.backup-*.yaml")
    assert "discarded unsupported settings: language.old, honorific" in first.stderr
    assert str(backup) in first.stderr
    assert "discarded" not in second.stderr


def test_early_argument_error_with_missing_config_fails_fast(tmp_path):
    config_path = tmp_path / "invalid-command.yaml"
    result = CliRunner().invoke(create_app(), ["-c", str(config_path), "unknown-command"])
    assert result.exit_code == 1
    assert "config file not found" in result.output
    assert not config_path.exists()


@pytest.mark.parametrize("scope", ["chapter", "full"])
def test_removed_glossary_scope_is_backed_up_and_discarded(tmp_path, scope):
    config_path = tmp_path / "retired-scope.yaml"
    content = f"llm:\n  preset: fake\npipeline:\n  glossary_scope: {scope}\n"
    config_path.write_text(content, encoding="utf-8")
    result = CliRunner().invoke(create_app(), ["-c", str(config_path), "models", "list"])
    assert result.exit_code == 0, result.output
    assert "Traceback" not in result.output
    assert "glossary_scope" not in config_path.read_text(encoding="utf-8")
    backups = list(tmp_path.glob("retired-scope.yaml.backup-*.yaml"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == content


def test_reconstruction_publication_failure_is_a_concise_configuration_error(tmp_path, monkeypatch):
    config_path = tmp_path / "old.yaml"
    original = "llm: {preset: fake}\nhonorific: {strategy: drop}\n"
    config_path.write_text(original, encoding="utf-8")

    def fail(*_):
        raise PublishError("synthetic locked file")

    monkeypatch.setattr("wenyi_core.config_rebuild._publish_config", fail)
    result = CliRunner().invoke(create_app(), ["-c", str(config_path), "models", "list"])
    assert result.exit_code == 1
    assert "Configuration error: synthetic locked file" in result.output
    assert "Traceback" not in result.output
    assert config_path.read_text(encoding="utf-8") == original
