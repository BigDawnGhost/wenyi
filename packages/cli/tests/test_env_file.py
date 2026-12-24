"""API keys from the .env file beside the configuration."""

import os

import pytest
from typer.testing import CliRunner
from wenyi_cli.cli import app

KEY = "DEEPSEEK_API_KEY"
OTHERS = ("MINERU_API_KEY", "OPENAI_API_KEY", "HTTP_PROXY")


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in (KEY, *OTHERS):
        # Setting it first makes monkeypatch remove what a command adds.
        monkeypatch.setenv(name, "x")
        monkeypatch.delenv(name)
    return tmp_path


def check(*root):
    return CliRunner().invoke(app, [*root, "models", "check"])


def test_a_missing_key_comes_from_the_file(clean):
    missing = check()
    assert missing.exit_code == 1 and KEY in missing.output
    assert str(clean / ".env") in missing.output.replace("\n", "")
    (clean / ".env").write_text(f"{KEY}=\n")
    assert check().exit_code == 1
    (clean / ".env").write_text(f"{KEY}=secret-value\n")
    found = check()
    assert found.exit_code == 0, found.output
    assert os.environ[KEY] == "secret-value"
    logs = "".join(p.read_text(encoding="utf-8") for p in (clean / "logs").iterdir())
    assert "secret-value" not in found.output + logs


@pytest.mark.parametrize(
    "content",
    [
        f"\ufeff{KEY}=secret-value\r\n",
        f'export {KEY}="secret-value"  # work\n',
        f"A=1\n{KEY} = 'secret-value'",
    ],
)
def test_common_spellings_are_understood(clean, content):
    (clean / ".env").write_bytes(content.encode())
    assert check().exit_code == 0
    assert os.environ[KEY] == "secret-value"


def test_the_environment_wins_and_other_entries_are_ignored(clean, monkeypatch):
    (clean / ".env").write_text(
        f"{KEY}=file\nMINERU_API_KEY=mineru\nOPENAI_API_KEY=unused\nHTTP_PROXY=http://127.0.0.1:1\n"
    )
    monkeypatch.setenv(KEY, "environment")
    assert check().exit_code == 0
    assert os.environ[KEY] == "environment" and os.environ["MINERU_API_KEY"] == "mineru"
    assert "OPENAI_API_KEY" not in os.environ and "HTTP_PROXY" not in os.environ


def test_the_file_belongs_to_the_configuration(clean):
    work = clean / "[work]"
    work.mkdir()
    (work / "config.yaml").write_text("llm: {preset: deepseek}\n")
    (clean / ".env").write_text(f"{KEY}=elsewhere\n")
    missing = check("-c", "[work]/config.yaml")
    assert missing.exit_code == 1
    assert str(work / ".env") in missing.output.replace("\n", "")
    (work / ".env").write_text(f"{KEY}=here\n")
    assert check("-c", "[work]/config.yaml").exit_code == 0
    assert os.environ[KEY] == "here"


def test_an_unreadable_file_is_reported_without_its_content(clean):
    (clean / ".env").write_bytes(f"{KEY}=secret-value\n".encode("utf-16"))
    result = check()
    assert result.exit_code == 1 and "UTF-8" in result.output
    assert "secret" not in result.output
