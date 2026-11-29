"""Public text-step imports and their dependency direction."""

import ast
import os
import subprocess
import sys
from importlib.util import resolve_name
from pathlib import Path

import pytest
import wenyi_core

assert wenyi_core.__file__ is not None
CORE = Path(wenyi_core.__file__).resolve().parent


@pytest.mark.parametrize("module", ["wenyi_core.sdk", "wenyi_core.sdk.steps"])
def test_pure_step_imports_do_not_load_heavy_modules(module):
    script = """
from importlib import import_module
import sys

sys.path.insert(0, sys.argv[1])
import_module(sys.argv[2])
forbidden = (
    "wenyi_core.agents", "wenyi_core.config", "wenyi_core.llm", "wenyi_core.models",
    "wenyi_core.pipeline", "wenyi_core.storage", "wenyi_cli",
    "wenyi_core.sdk.clients", "wenyi_core.sdk.steps.models",
)
loaded = sorted(
    name for name in sys.modules
    if any(name == prefix or name.startswith(prefix + ".") for prefix in forbidden)
)
assert not loaded, loaded
"""
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-c", script, str(CORE.parent), module],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def _imports(path: Path) -> set[str]:
    package = ".".join(("wenyi_core", *path.relative_to(CORE).parts[:-1]))
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = resolve_name("." * node.level + (node.module or ""), package)
            names.add(module)
            names.update(f"{module}.{alias.name}" for alias in node.names)
    return names


def test_sdk_steps_have_no_top_level_alias_and_core_does_not_import_sdk():
    paths = list(CORE.rglob("*.py"))
    owners = {path.relative_to(CORE).parts[0] for path in paths}
    assert {"agents", "i18n", "llm", "pipeline", "sdk", "storage"} <= owners
    assert not owners.intersection({"steps", "steps.py"}), "Text steps belong in wenyi_core.sdk"
    violations = []
    for path in paths:
        owner = path.relative_to(CORE).parts[0]
        forbidden = ("wenyi_core.steps",)
        if owner != "sdk":
            forbidden += ("wenyi_core.sdk",)
        for module in sorted(_imports(path)):
            if any(module == prefix or module.startswith(prefix + ".") for prefix in forbidden):
                violations.append(f"{path.relative_to(CORE)} imports {module}")
    assert not violations, "\n".join(violations)


def test_sdk_translation_step_keeps_bound_context_when_preparing_a_selection():
    from wenyi_core.config import Config
    from wenyi_core.sdk.clients import ModelRequest, model_client
    from wenyi_core.sdk.steps import Passage
    from wenyi_core.sdk.steps.models import PromptInput, translate_step

    rows = (
        Passage("unselected", "Tide rises."),
        Passage("saved", "Tide rises.", ""),
        Passage("selected", "Tide rises."),
    )
    context = {
        "book_synopsis": "Synopsis from the host.",
        "chapter_digest": "Digest from the host.",
        "next_source": "Lookahead from the host.",
    }
    sent = []

    def generate(request: ModelRequest) -> str:
        sent.append(list(request.messages))
        return '{"translations": ["潮水涨了。"]}'

    def prompt(request: PromptInput) -> list[dict[str, str]]:
        assert request.passages == (rows[2],)
        messages = request.default_messages()
        for name, text in context.items():
            assert getattr(request, name) == text
            assert any(text in message["content"] for message in messages)
        return messages

    step = translate_step(
        Config(source_lang="en", target_lang="zh"),
        client=model_client(generate),
        prompt=prompt,
        book_synopsis=context["book_synopsis"],
        chapter_digest=context["chapter_digest"],
        next_source=context["next_source"],
    )
    prepared = step.prepare(rows, only=["selected", "saved"])
    assert not sent
    edited = [{"role": "user", "content": "Use these replacement instructions."}]
    result = prepared.run(messages=edited)
    assert result[0] is rows[0]
    assert result[1] is rows[1]
    assert result[2] == Passage("selected", "Tide rises.", "潮水涨了。")
    assert sent == [edited]


def test_native_html_passage_ids_do_not_depend_on_process_hash_seed(tmp_path):
    source = tmp_path / "short.html"
    source.write_text("<html><body><h1>Port</h1><p>Same text.</p></body></html>", encoding="utf-8")
    script = """
import sys
from wenyi_core.config import Config, SegmentConfig
from wenyi_core.sdk.documents import parse_book
book = parse_book(sys.argv[1], Config(source_lang="en", segment=SegmentConfig(max_tokens_per_segment=0)))
print([p.id for p in book.passages()])
"""
    results = [
        subprocess.check_output(
            [sys.executable, "-c", script, str(source)],
            cwd=tmp_path,
            env={**os.environ, "PYTHONHASHSEED": seed},
            text=True,
        )
        for seed in ("1", "2")
    ]
    assert results[0] == results[1]
