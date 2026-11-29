"""Every checked-in SDK recipe should work as an external script, with no live model."""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[4] / "examples" / "sdk"
RECIPES = sorted(EXAMPLES.glob("*.py"))
assert any(script.name == "reference_workflow.py" for script in RECIPES)


@pytest.mark.parametrize("script", RECIPES, ids=lambda path: path.stem)
def test_sdk_example(script, tmp_path):
    args = [str(tmp_path)] if script.name == "write_editions.py" else []
    if script.name == "reference_workflow.py":
        # Also catch indirect imports: a public wrapper must not quietly enter the book runtime.
        command = [
            "-c",
            "import sys, runpy; runpy.run_path(sys.argv[1], run_name='__main__'); "
            "assert not {'wenyi_cli', 'wenyi_core.pipeline.orchestrator', "
            "'wenyi_core.sdk.books', 'wenyi_core.storage.file'}.intersection(sys.modules)",
        ]
    else:
        command = []
    subprocess.run(
        [sys.executable, "-I", *command, str(script), *args], cwd=tmp_path, check=True, timeout=60
    )


def test_reference_recipe_does_not_use_pipeline_internals_or_project_storage():
    tree = ast.parse((EXAMPLES / "reference_workflow.py").read_text(encoding="utf-8"))
    modules = {
        module
        for node in ast.walk(tree)
        if isinstance(node, (ast.ImportFrom, ast.Import))
        for module in (
            [node.module or ""]
            if isinstance(node, ast.ImportFrom)
            else [n.name for n in node.names]
        )
        if module.startswith("wenyi_core")
    }
    assert modules
    for module in modules:
        assert module == "wenyi_core.config" or module.startswith("wenyi_core.sdk.")
        assert module != "wenyi_core.sdk.books", "The recipe must compose independent operations"
