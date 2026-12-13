"""Lightweight architecture tests protecting the thin orchestrator facade.
Forbid direct steps/formats/glossary/llm imports, thread pools and
direct parsing/model/export calls. Require every extracted service to be assembled.
Forbid lower-layer imports of orchestrator and agent imports of pipeline; agents may use
top-level review models. Platform adapters reach orchestration through injected ports,
never the facade class.

Run these checks with pytest; the module holds no unittest suite.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import pathlib
import subprocess
import sys
from functools import lru_cache

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
TRANS_NOVEL_DIR = REPO_ROOT / "packages" / "core" / "wenyi_core"
CLI_DIR = REPO_ROOT / "packages" / "cli" / "wenyi_cli"
BACKEND_DIR = REPO_ROOT / "packages" / "backend" / "wenyi_backend"
API_DIR = REPO_ROOT / "apps" / "api" / "wenyi_api"
DESKTOP_BACKEND_DIR = REPO_ROOT / "apps" / "desktop" / "backend" / "wenyi_desktop"
PIPELINE_DIR = TRANS_NOVEL_DIR / "pipeline"
STEPS_DIR = TRANS_NOVEL_DIR / "steps"
AGENTS_DIR = STEPS_DIR / "agents"
TEXT_DIR = TRANS_NOVEL_DIR / "text"
FORMATS_DIR = TRANS_NOVEL_DIR / "formats"
MODELS_DIR = TRANS_NOVEL_DIR / "models"

# Third-party packages a pure data model may use. Anything that opens a socket, a file or
# a database would make importing a model observable at run time, which defeats the point.
MODELS_ALLOWED_THIRD_PARTY = frozenset({"pydantic", "pydantic_core", "typing_extensions"})

# Standard-library roots that are data-only and therefore safe in a pure model module.
_STDLIB_DATA_MODULES = frozenset(
    {
        "__future__",
        "collections",
        "dataclasses",
        "enum",
        "json",
        "sqlite3",
        "typing",
        "typing_extensions",
    }
)

SERVICE_MODULES = (
    "runtime",
    "preparation",
    "annotations",
    "translation",
    "review_workflow",
    "review_autofix",
    "finalization",
)

FORBIDDEN_TOP_LEVEL = (
    "formats",
    "glossary",
    "llm",
    "steps",
)

PIPELINE_MODULE = "wenyi_core.pipeline"
ORCHESTRATOR_MODULE = f"{PIPELINE_MODULE}.orchestrator"

# Production surfaces that must reach orchestration through ports. The CLI is absent on
# purpose: driving the orchestrator is its documented role. Test trees are skipped below.
ORCHESTRATOR_SCAN_ROOTS = (BACKEND_DIR, API_DIR, DESKTOP_BACKEND_DIR)

# The one module allowed to bind the concrete facade to the WorkflowRunner port. Every
# other platform module receives the port, so no legacy import can hide behind it.
ORCHESTRATOR_COMPOSITION_BOUNDARIES = ("packages/backend/wenyi_backend/execution/bindings.py",)

# Repository-relative path -> why the facade import is still accepted. Empty since B5
# replaced the operations.py import with the narrow execution port.
ORCHESTRATOR_IMPORT_EXEMPTIONS: dict[str, str] = {}

# Agent source path (relative to agents/) -> why a pipeline import is still accepted.
AGENT_PIPELINE_EXEMPTIONS: dict[str, str] = {}


@lru_cache(maxsize=None)
def _parsed(path: pathlib.Path) -> ast.Module:
    """Parse each scanned module once; the suites below never rewrite product sources."""
    return ast.parse(path.read_text(encoding="utf-8"))


def _pipeline_module_path(name: str) -> pathlib.Path:
    """Locate a pipeline module wherever its stage sub-package put it."""
    direct = PIPELINE_DIR / f"{name}.py"
    if direct.is_file():
        return direct
    matches = sorted(PIPELINE_DIR.glob(f"*/{name}.py"))
    assert len(matches) == 1, f"{name} is not a single module under {PIPELINE_DIR}"
    return matches[0]


def _module_source(name: str) -> str:
    return _pipeline_module_path(name).read_text(encoding="utf-8")


def _pipeline_package(name: str) -> str:
    """Dotted module name for a pipeline module, following its stage sub-package."""
    relative = _pipeline_module_path(name).relative_to(PIPELINE_DIR).with_suffix("")
    return ".".join((PIPELINE_MODULE, *relative.parts))


def _module_package(root: pathlib.Path, path: pathlib.Path) -> str:
    """Return the dotted package that owns a module file."""
    return ".".join((root.name, *path.relative_to(root).parts[:-1]))


def _imported_modules_from_source(source: str, package: str) -> set[str]:
    """Expand import statements into every absolute module name they can reach.

    Relative imports resolve against the owning package. Each alias is also appended to
    the enclosing module, so "from .. import agents" exposes both wenyi_core and
    wenyi_core.steps.agents instead of only the parent package.
    """
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = importlib.util.resolve_name("." * node.level + (node.module or ""), package)
            imported.add(module)
            imported.update(f"{module}.{alias.name}" for alias in node.names)
    return imported


def _imported_modules(path: pathlib.Path, root: pathlib.Path = TRANS_NOVEL_DIR) -> set[str]:
    """Return the absolute module names a file under root imports."""
    return _imported_modules_from_source(
        path.read_text(encoding="utf-8"), _module_package(root, path)
    )


def _matches(module: str, names: tuple[str, ...]) -> bool:
    """True when a module name is one of names or lives below it."""
    return any(module == name or module.startswith(f"{name}.") for name in names)


def _domain_families() -> tuple[str, ...]:
    return tuple(f"wenyi_core.{name}" for name in FORBIDDEN_TOP_LEVEL)


def _forbidden_orchestrator_imports(source: str) -> set[str]:
    """Return the imports of a source text that the orchestrator boundary rejects."""
    return {
        module
        for module in _imported_modules_from_source(source, PIPELINE_MODULE)
        if _matches(module, _domain_families())
    }


def _repo_relative(path: pathlib.Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


def _is_test_module(path: pathlib.Path, root: pathlib.Path) -> bool:
    """Tests may compose the facade directly; only production code is scanned."""
    return path.name.startswith("test_") or "tests" in path.relative_to(root).parts


def test_language_policy_has_no_runtime_or_storage_dependencies():
    paths = list((TRANS_NOVEL_DIR / "i18n" / "policy").rglob("*.py"))
    assert paths, "The policy boundary check must inspect actual modules"
    forbidden = ("pipeline", "steps", "glossary", "formats", "storage", "llm")
    families = tuple(f"wenyi_core.{name}" for name in forbidden)
    for path in paths:
        for module in _imported_modules(path):
            assert not _matches(module, families), f"{path}: {module}"


def test_command_modules_do_not_import_cli_entry_point():
    """Command helpers receive dependencies instead of importing application globals."""
    paths = list((CLI_DIR / "commands").rglob("*.py"))
    assert paths, "The command architecture check must inspect actual CLI modules"
    for path in paths:
        for module in _imported_modules(path, CLI_DIR):
            assert not _matches(module, ("wenyi_cli.cli",)), f"{path}: {module}"


def test_orchestrator_has_no_domain_imports():
    """Allow the orchestrator to depend only on config and sibling pipeline services."""
    rejected = _forbidden_orchestrator_imports(_module_source("orchestrator"))
    assert not rejected, f"orchestrator.py 不得直接导入 {sorted(rejected)}"


def test_parser_flags_relative_domain_import():
    """A relative import resolves to the forbidden package and its member."""
    imported = _imported_modules_from_source("from ..steps import base", PIPELINE_MODULE)
    assert imported == {"wenyi_core.steps", "wenyi_core.steps.base"}
    assert _forbidden_orchestrator_imports("from ..steps import base") == {
        "wenyi_core.steps",
        "wenyi_core.steps.base",
    }


def test_parser_flags_absolute_domain_import():
    """An absolute import names the forbidden package through its alias."""
    assert _forbidden_orchestrator_imports("import wenyi_core.steps") == {"wenyi_core.steps"}


def test_parser_flags_package_relative_domain_import():
    """A module-less relative import must expand each alias, not only its parent package."""
    imported = _imported_modules_from_source("from .. import steps", PIPELINE_MODULE)
    assert imported == {"wenyi_core", "wenyi_core.steps"}
    assert _forbidden_orchestrator_imports("from .. import steps") == {"wenyi_core.steps"}


def test_parser_flags_aliased_package_relative_domain_import():
    """An aliased module-less relative import resolves exactly like the unaliased form."""
    assert _forbidden_orchestrator_imports("from .. import steps as S") == {"wenyi_core.steps"}


def test_orchestrator_has_no_thread_pool():
    """Thread pools belong to domain services, not the orchestrator."""
    source = _module_source("orchestrator")
    assert "concurrent.futures" not in source
    assert not any(
        "futures" in module for module in _imported_modules(PIPELINE_DIR / "orchestrator.py")
    )
    for node in ast.walk(ast.parse(source)):
        assert not (isinstance(node, ast.Name) and node.id == "ThreadPoolExecutor"), (
            "orchestrator.py 不得直接使用 ThreadPoolExecutor"
        )


def test_orchestrator_does_not_call_domain_functions():
    """Forbid direct parsing, model and export calls in the orchestrator."""
    source = _module_source("orchestrator")
    for forbidden in ("load_document(", "complete_json("):
        assert forbidden not in source
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id != "assemble"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            assert node.func.attr not in ("load_document", "complete_json")


def test_orchestrator_does_not_touch_glossary_store_directly():
    """Storage owns glossary lifetime; the orchestrator cannot reference it directly."""
    assert "GlossaryStore" not in _module_source("orchestrator")


def test_orchestrator_wires_all_services():
    """Require the orchestrator to assemble every extracted service.

    Checked against the parsed import graph rather than the source text, so a stage
    sub-package can move without the assertion silently passing on a dead string.
    """
    path = _pipeline_module_path("orchestrator")
    imported = _imported_modules(path)
    for name in SERVICE_MODULES:
        expected = _pipeline_package(name)
        assert expected in imported, f"orchestrator does not assemble {expected}: {imported}"


PIPELINE_STAGES = ("run", "prepare", "translate", "annotate", "review", "autofix", "finalize")


def test_pipeline_modules_live_in_a_stage_subpackage():
    """Every pipeline module belongs to exactly one stage, except what wraps all of them.

    Without this, a new module can drift back to the flat layout and the sub-packages stop
    describing the workflow they were created to describe.
    """
    flat = sorted(path.name for path in PIPELINE_DIR.glob("*.py"))
    assert flat == ["__init__.py", "customization.py", "orchestrator.py", "workflow.py"], flat
    staged: dict[str, str] = {}
    for stage in PIPELINE_STAGES:
        directory = PIPELINE_DIR / stage
        assert directory.is_dir(), f"missing stage package {stage}"
        assert (directory / "__init__.py").is_file(), f"{stage} has no __init__.py"
        for path in sorted(directory.glob("*.py")):
            if path.name == "__init__.py":
                continue
            assert path.stem not in staged, (
                f"{path.stem} appears in {staged[path.stem]} and {stage}"
            )
            staged[path.stem] = stage
    assert staged["glossary_notes"] == "translate"
    assert len(staged) == 28, sorted(staged)


# Stage -> sibling stages it may use besides run/. Changed wording needs new alignment, and
# verification writes the same traces as the review it checks.
STAGE_IMPORTS = {
    "translate": {"annotate"},
    "autofix": {"annotate", "review"},
}


def test_pipeline_stage_packages_do_not_import_across_unrelated_stages():
    """A stage may depend on run/ (shared runtime) but not on a sibling workflow stage.

    prepare, translate, annotate, review, autofix and finalize are ordered phases; any other
    import between them would mean the order is no longer the orchestrator's to decide.
    """
    used: dict[str, set[str]] = {}
    for stage in PIPELINE_STAGES:
        for path in sorted((PIPELINE_DIR / stage).glob("*.py")):
            for module in _imported_modules(path):
                if not module.startswith(PIPELINE_MODULE + "."):
                    continue
                target = module.split(".")[2]
                if target in PIPELINE_STAGES and target not in (stage, "run"):
                    used.setdefault(stage, set()).add(target)
    assert used == STAGE_IMPORTS


def test_pipeline_runstore_shim_is_gone():
    """B5 moved the primitives to storage/; a leftover shim would keep two owners alive."""
    assert not (PIPELINE_DIR / "runstore.py").exists()
    storage = importlib.import_module("wenyi_core.storage.run_store")
    for name in ("RunStore", "source_sha256", "translation_run_dir", "STATUS_DONE"):
        assert hasattr(storage, name), name


def test_no_lower_module_imports_orchestrator():
    """Forbid reverse imports of orchestrator from lower layers.

    The package __init__ and BookWorkflow sit above the facade by design.
    """
    above = {PIPELINE_DIR / name for name in ("__init__.py", "orchestrator.py", "workflow.py")}
    for path in PIPELINE_DIR.rglob("*.py"):
        if path in above:
            continue
        name = path.relative_to(PIPELINE_DIR).as_posix()
        for module in _imported_modules(path):
            assert "orchestrator" not in module.split("."), (
                f"{name} must not import the orchestrator: {module}"
            )


def test_runtime_uses_neutral_language_module():
    """Shared Runtime cannot depend on the preparation service."""
    imported = _imported_modules(_pipeline_module_path("runtime"))
    assert "wenyi_core.i18n.languages" in imported
    assert "wenyi_core.pipeline.prepare.preparation" not in imported


def test_preparation_usage_and_file_migration_have_independent_owners():
    for name in ("book_understanding", "runtime_usage"):
        path = _pipeline_module_path(name)
        assert path.is_file()
        imports = _imported_modules(path)
        assert "wenyi_core.pipeline.run.runtime" not in imports
        assert "wenyi_core.pipeline.prepare.preparation" not in imports
        assert "self._runtime" not in path.read_text(encoding="utf-8")
    runtime = _module_source("runtime")
    assert "UsageCoordinator(self.client)" in runtime
    assert "prepare_usage_commit(" not in runtime
    preparation = _module_source("preparation")
    assert "BookUnderstandingService(" in preparation
    assert "ThreadPoolExecutor" not in preparation
    command = (CLI_DIR / "model_commands.py").read_text(encoding="utf-8")
    assert "migrate_usage_ledgers(run_dir)" in command
    assert "_write_json" not in command
    assert "RunStore" not in command


def test_services_exist_as_pure_modules():
    """Extracted modules must import independently and expose their service classes."""
    classes = {
        "runtime": "PipelineRuntime",
        "preparation": "PreparationService",
        "annotations": "AnnotationService",
        "translation": "TranslationService",
        "review_workflow": "ReviewService",
        "review_autofix": "ReviewAutofixService",
        "finalization": "AssemblyService",
    }
    for module_name, class_name in classes.items():
        module = importlib.import_module(_pipeline_package(module_name))
        assert hasattr(module, class_name), f"{module_name}.{class_name} is missing"


def test_agents_do_not_import_pipeline_orchestration():
    """Agents may use pure review models, never pipeline orchestration or state."""
    violations: dict[str, set[str]] = {}
    scanned = 0
    for path in sorted(AGENTS_DIR.rglob("*.py")):
        scanned += 1
        hits = {
            module for module in _imported_modules(path) if _matches(module, (PIPELINE_MODULE,))
        }
        if hits:
            violations[path.relative_to(AGENTS_DIR).as_posix()] = hits
    assert scanned, "The agent boundary check must inspect actual modules"
    unexpected = {
        name: hits for name, hits in violations.items() if name not in AGENT_PIPELINE_EXEMPTIONS
    }
    assert not unexpected, f"agents must not import {PIPELINE_MODULE}: {unexpected}"
    stale = sorted(set(AGENT_PIPELINE_EXEMPTIONS) - set(violations))
    assert not stale, f"Unused exemptions; delete them: {stale}"


def test_platform_layers_do_not_import_the_orchestrator():
    """Platform adapters receive orchestration through ports instead of the facade."""
    importers: dict[str, set[str]] = {}
    scanned = 0
    for root in ORCHESTRATOR_SCAN_ROOTS:
        for path in sorted(root.rglob("*.py")):
            if _is_test_module(path, root):
                continue
            scanned += 1
            if _repo_relative(path) in ORCHESTRATOR_COMPOSITION_BOUNDARIES:
                continue
            hits = {
                module
                for module in _imported_modules(path, root)
                if _matches(module, (ORCHESTRATOR_MODULE,))
            }
            if hits:
                importers[_repo_relative(path)] = hits
    assert scanned, "The platform boundary check must inspect actual modules"
    unexpected = {
        path: hits for path, hits in importers.items() if path not in ORCHESTRATOR_IMPORT_EXEMPTIONS
    }
    assert not unexpected, f"Platform code must not import {ORCHESTRATOR_MODULE}: {unexpected}"
    stale = sorted(set(ORCHESTRATOR_IMPORT_EXEMPTIONS) - set(importers))
    assert not stale, f"Unused exemptions; delete them: {stale}"
    # A composition boundary that stopped importing the facade would silently stop
    # exercising the port, so the declaration has to stay true.
    for boundary in ORCHESTRATOR_COMPOSITION_BOUNDARIES:
        source = (REPO_ROOT / boundary).read_text(encoding="utf-8")
        assert ORCHESTRATOR_MODULE in source, f"{boundary} must bind {ORCHESTRATOR_MODULE}"


def test_glossary_never_imports_agents():
    """Agents format prompts and call models; glossary stores terms and matches text.

    The extractor used to live in `glossary`, which made this a two-way edge. It is now an
    agent, so `agents -> glossary` is the only direction and the store stays model-free.
    """
    scanned = 0
    for path in sorted((TRANS_NOVEL_DIR / "glossary").rglob("*.py")):
        scanned += 1
        for module in _imported_modules(path):
            assert not _matches(module, ("wenyi_core.steps.agents",)), (
                f"{path.relative_to(TRANS_NOVEL_DIR)} imports {module}"
            )
    assert scanned, "The glossary boundary check must inspect actual modules"


def test_glossary_extractor_is_an_agent():
    """The extractor belongs with the model tasks, not with the term store."""
    assert not (TRANS_NOVEL_DIR / "glossary" / "extractor.py").exists()
    module = importlib.import_module("wenyi_core.steps.agents.glossary_extractor")
    assert hasattr(module, "GlossaryExtractor")
    assert hasattr(module, "TranslatedSegmentEvidence")


def test_review_agents_use_contracts_instead_of_concrete_storage_or_evidence():
    """Agents cannot acquire book state or bypass the evidence-query boundary."""
    forbidden = (
        "wenyi_core.pipeline",
        "wenyi_core.review.run_store",
        "wenyi_core.review.evidence",
    )
    for path in AGENTS_DIR.rglob("*.py"):
        for module in _imported_modules(path):
            assert not _matches(module, forbidden), (
                f"{path.relative_to(TRANS_NOVEL_DIR)} imports {module}"
            )


def test_review_conflicts_and_contracts_have_no_execution_dependencies():
    """Decision rules and ports do not import model calls or concrete Review I/O."""
    forbidden = (
        "wenyi_core.steps.agents",
        "wenyi_core.llm",
        "wenyi_core.pipeline",
        "wenyi_core.review.run_store",
        "wenyi_core.review.evidence",
    )
    for name in ("conflicts", "contracts", "session", "autofix_models"):
        for module in _imported_modules(TRANS_NOVEL_DIR / "review" / f"{name}.py"):
            assert not _matches(module, forbidden), f"{name} imports {module}"


def test_review_chunk_and_arbiter_depend_only_on_the_shared_action_protocol():
    """Neither caller may borrow the other private validation or prompt logic."""
    for name, other in (("review_loop", "review_arbiter"), ("review_arbiter", "review_loop")):
        imported = _imported_modules(AGENTS_DIR / f"{name}.py")
        assert "wenyi_core.steps.agents.review_actions" in imported
        assert not any(
            _matches(module, (f"wenyi_core.steps.agents.{other}",)) for module in imported
        )


def test_review_package_exports_core_types():
    """The top-level review package exposes pure types without storage exports."""
    review = importlib.import_module("wenyi_core.review")
    names = {
        "SegmentRef",
        "ReviewOutcome",
        "ReviewLoopOutcome",
        "review_candidate_id",
    }
    assert set(review.__all__) == names
    for name in names:
        assert hasattr(review, name), f"wenyi_core.review.{name} 缺失"
    assert not hasattr(review, "ReviewRunStore")


def test_review_models_have_no_application_dependencies():
    """Shared value types must not load agents, providers or persistent stores."""
    path = TRANS_NOVEL_DIR / "review" / "models.py"
    for node in ast.walk(_parsed(path)):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0, "review models use absolute imports only"
    for module in _imported_modules(path):
        assert not _matches(module, ("wenyi_core",)), f"review models import {module}"


def test_shared_markup_has_no_workflow_or_archive_dependencies():
    """The DOM and style layer may use text contracts, never models that call providers."""
    paths = list((FORMATS_DIR / "markup").rglob("*.py"))
    assert paths, "The markup boundary must inspect real modules"
    allowed = ("wenyi_core.formats.markup", "wenyi_core.models", "wenyi_core.text")
    for path in paths:
        for module in _imported_modules(path):
            assert module.split(".")[0] != "docx", (path, module)
            if module.startswith("wenyi_core."):
                assert _matches(module, allowed), (path, module)


def test_text_contracts_are_format_and_runtime_independent():
    paths = list(TEXT_DIR.rglob("*.py"))
    assert paths, "The text boundary must inspect real modules"
    for path in paths:
        for module in _imported_modules(path):
            if module.startswith("wenyi_core."):
                assert _matches(module, ("wenyi_core.text", "wenyi_core.errors")), (path, module)
    for path in (TEXT_DIR / "alignment").rglob("*.py"):
        for module in _imported_modules(path):
            if not module.startswith("wenyi_core"):
                assert module.split(".")[0] in {
                    "__future__",
                    "collections",
                    "dataclasses",
                    "hashlib",
                    "re",
                    "typing",
                }, (path, module)
    agent_imports = _imported_modules(AGENTS_DIR / "annotation_aligner.py")
    assert any(module.startswith("wenyi_core.text.alignment") for module in agent_imports)


def test_writers_do_not_import_reader_private_helpers():
    paths = list((FORMATS_DIR / "assemble").rglob("*.py"))
    assert paths, "The writer boundary must inspect real modules"
    for path in paths:
        for module in _imported_modules(path):
            assert ".epub_reader" not in module, (path, module)
            assert ".docx_reader._" not in module, (path, module)


def test_formats_never_import_models_steps_or_workflows():
    """Reading and writing documents must work without a model, a workflow or a project."""
    paths = list(FORMATS_DIR.rglob("*.py"))
    assert paths, "The format boundary must inspect real modules"
    for path in paths:
        for module in _imported_modules(path):
            assert not _matches(module, (PIPELINE_MODULE, "wenyi_core.steps", "wenyi_core.llm")), (
                path,
                module,
            )


def test_file_helpers_are_a_leaf():
    """Every layer writes files through these helpers, so they may not know any layer."""
    paths = list((TRANS_NOVEL_DIR / "files").rglob("*.py"))
    assert paths, "The file helper boundary must inspect real modules"
    for path in paths:
        for module in _imported_modules(path):
            if module.startswith("wenyi_core."):
                assert _matches(module, ("wenyi_core.files", "wenyi_core.errors")), (path, module)


def test_autofix_publisher_has_no_candidate_or_model_dependencies():
    for module in _imported_modules(_pipeline_module_path("autofix_publish")):
        assert not module.startswith(("wenyi_core.steps", "wenyi_core.llm")), module
        assert "autofix_candidates" not in module
        assert "autofix_verification" not in module


def test_models_package_is_zero_dependency():
    """A model must be importable without another wenyi_core subpackage behind it.

    This is what lets markup, storage and pipeline share one Segment without importing each
    other; a single sibling import here would silently restore the cycle the split removed.
    `wenyi_core.errors` is the one allowed exception: it holds the product-wide base class
    and imports nothing, so it cannot reintroduce a cycle.
    """
    modules = sorted(MODELS_DIR.glob("*.py"))
    assert modules, "The models boundary check must inspect actual modules"
    for path in modules:
        for module in _imported_modules(path):
            if not module.startswith("wenyi_core"):
                continue
            assert _matches(module, ("wenyi_core.models", "wenyi_core.errors")), (
                f"{path.name} imports {module}"
            )


def test_models_import_only_data_libraries():
    """Every import that runs at import time must be data-only.

    A whitelist rather than a blacklist: a new dependency has to be justified in this test,
    so a model cannot quietly start opening sockets or files.
    """
    scanned = 0
    for path in sorted(MODELS_DIR.glob("*.py")):
        scanned += 1
        for node in ast.walk(_parsed(path)):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            else:
                continue
            for name in names:
                root = name.split(".")[0]
                if not root or not sys.stdlib_module_names.__contains__(root):
                    assert root in MODELS_ALLOWED_THIRD_PARTY, f"{path.name} imports {name}"
                else:
                    assert root in _STDLIB_DATA_MODULES, f"{path.name} imports {name}"
    assert scanned, "The models boundary check must inspect actual modules"


def test_models_package_exports_the_shared_records():
    """The records every layer names must be reachable from the package root."""
    models = importlib.import_module("wenyi_core.models")
    expected = {
        "Chapter",
        "Document",
        "GlossaryTerm",
        "IngestError",
        "Segment",
    }
    assert expected <= set(models.__all__), sorted(expected - set(models.__all__))
    for name in expected:
        assert hasattr(models, name), f"wenyi_core.models.{name} is missing"


def test_pdf_bridge_does_not_import_the_ingest_pipeline():
    """The bridge raises IngestError from models, so it never loads a parser."""
    paths = sorted((FORMATS_DIR / "pdf_bridge").rglob("*.py"))
    assert paths, "The bridge boundary must inspect real modules"
    for path in paths:
        for module in _imported_modules(path):
            assert not _matches(module, ("wenyi_core.formats.ingest",)), f"{path.name}: {module}"


STORAGE_DIR = TRANS_NOVEL_DIR / "storage"

# Undeclared state paths FileStorage exposes to tests and CLI presentation. Shrinking this
# set is the remaining work of D2-A-04; growing it is a new contract leak.
FILE_STORAGE_PATH_GAPS = {
    "chapter_path",
    "event_log_path",
    "glossary_path",
    "initialization_path",
    "manifest_path",
    "usage_path",
}


LLM_DIR = TRANS_NOVEL_DIR / "llm"


def test_llm_operation_names_imports_nothing():
    """The names module is what lets config and llm.configuration point at each other.

    It has to stay import-free: any wenyi_core import here rebuilds the cycle it exists to
    break, and that cycle only stayed hidden behind a TYPE_CHECKING block and lazy imports.
    """
    path = LLM_DIR / "operation_names.py"
    assert path.is_file()
    imported = _imported_modules(path)
    assert not [module for module in imported if module.startswith("wenyi_core")], imported
    source = path.read_text(encoding="utf-8")
    assert "pydantic" not in source, "operation names must stay dependency-free"


def test_llm_operation_names_match_the_registry():
    """A name list that drifts from the registry would validate the wrong IDs."""
    from wenyi_core.llm.operation_names import OPERATION_NAMES
    from wenyi_core.llm.operations import OPERATIONS

    assert set(OPERATION_NAMES) == set(OPERATIONS), sorted(set(OPERATION_NAMES) ^ set(OPERATIONS))
    assert len(OPERATION_NAMES) == len(set(OPERATION_NAMES)), "duplicate operation name"


def test_llm_configuration_does_not_import_the_operation_registry():
    """Validation only needs the names; importing the registry restores the cycle."""
    imported = _imported_modules(LLM_DIR / "configuration.py")
    assert "wenyi_core.llm.operation_names" in imported
    assert "wenyi_core.llm.operations" not in imported, imported


def test_config_module_has_no_top_level_llm_operations_import():
    """config.py may reach llm.configuration, but never the registry at import time."""
    source = (TRANS_NOVEL_DIR / "config.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("llm.operations"):
            raise AssertionError("config.py imports llm.operations at module level")
        if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("llm.routing"):
            raise AssertionError("config.py imports llm.routing at module level")


def test_storage_layer_never_imports_pipeline():
    """Storage owns the run-state primitives; it cannot reach up into workflow or model code."""
    scanned = 0
    for path in sorted(STORAGE_DIR.rglob("*.py")):
        scanned += 1
        for module in _imported_modules(path):
            assert not _matches(module, (PIPELINE_MODULE, "wenyi_core.steps")), (
                f"{path.relative_to(TRANS_NOVEL_DIR)} imports {module}"
            )
    assert scanned, "The storage boundary check must inspect actual modules"


def _declared_storage_names() -> set[str]:
    """Every name the Storage port spells out, including documented path gaps."""
    protocol = (STORAGE_DIR / "protocol.py").read_text(encoding="utf-8")
    return {
        node.name
        for node in ast.walk(ast.parse(protocol))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def test_file_storage_has_no_catch_all_attribute_forwarding():
    """A __getattr__ would satisfy any future typo with a RunStore method instead of failing."""
    source = (STORAGE_DIR / "file.py").read_text(encoding="utf-8")
    assert "__getattr__" not in source
    defined = {
        node.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    undeclared = sorted(
        name
        for name in defined - _declared_storage_names()
        if not name.startswith("_") and not name.isupper()
    )
    # State-file paths the CLI presents but the port does not declare yet. They are a
    # measured contract gap, not evidence that forwarding is acceptable.
    assert set(undeclared) <= FILE_STORAGE_PATH_GAPS, undeclared
    assert FILE_STORAGE_PATH_GAPS == {
        "chapter_path",
        "event_log_path",
        "glossary_path",
        "initialization_path",
        "manifest_path",
        "usage_path",
    }


# Packages any workflow needs around its model steps: configuration, text, state, accounting
# and records. They are not steps, and nothing here builds a prompt or reads a document.
WORKFLOW_FOUNDATION = (
    "config",
    "errors",
    "events",
    "files",
    "glossary",
    "i18n",
    "llm",
    "models",
    "review",
    "storage",
    "text",
    "timing",
)

# The built-in workflow uses the public names, which an outside workflow imports as well. What
# is left here connects *saved book state* (paragraph metadata, derived EPUBs) to readers and
# writers. This list may only shrink: give an outside workflow the same ability instead.
PIPELINE_FORMAT_IMPORTS = {
    "assemble.policy": {"WRITER_OPERATIONS", "export_plan"},
    "assemble.writer": {"assemble", "validate_output_path"},
    "assemble.writer_common": {"default_output_format", "validate_pdf_source_format"},
    "documents": {"note_anchors", "paragraph_unit"},
    "ingest.epub_reader": {"peek_epub_title", "read_epub"},
    "ingest.fb2_reader": {"peek_fb2_title"},
    "ingest.pdf_reader": {"cached_epub_source"},
    "ingest.segmenter": {"batch_segments", "load_document"},
    "markup.contracts": {"ANNOTATION_META_KEY"},
    "markup.docx_styles": {
        "merge_align_results",
        "needs_alignment",
        "proportional_range_placements",
    },
    "markup.objects": {"OBJECT_SCHEMA_VERSION", "annotation_placements", "object_anchors"},
}


def test_built_in_workflow_imports_wenyi_core_like_an_outside_one():
    """Self-hosting: every step comes from ``import wenyi_core``, and a copy would work too."""
    import wenyi_core

    foundation = tuple(f"wenyi_core.{name}" for name in WORKFLOW_FOUNDATION)
    formats: dict[str, set[str]] = {}
    steps: set[str] = set()
    for path in PIPELINE_DIR.rglob("*.py"):
        depth = len(path.relative_to(PIPELINE_DIR).parts)
        for node in ast.walk(_parsed(path)):
            if isinstance(node, ast.Import):
                assert not [a.name for a in node.names if a.name.startswith("wenyi_core")], path
            if not isinstance(node, ast.ImportFrom):
                continue
            names = {alias.name for alias in node.names}
            assert node.level <= depth, f"{path}:{node.lineno} leaves the package relatively"
            module = node.module or ""
            if node.level or not _matches(module, ("wenyi_core",)):
                continue
            assert not [name for name in names if name.startswith("_")], f"{path}: {names}"
            if module == "wenyi_core":
                assert names <= set(wenyi_core.__all__), f"{path}: {names}"
                steps |= names
            elif module.startswith("wenyi_core.formats."):
                formats.setdefault(module.removeprefix("wenyi_core.formats."), set()).update(names)
            else:
                assert _matches(module, foundation), f"{path}: {module}"
    assert formats == PIPELINE_FORMAT_IMPORTS
    assert {"Translator", "Polisher", "Reviewer", "Aligner", "Analyst", "TermExtractor"} <= steps


def test_only_the_public_steps_use_agents():
    """Prompts and reply protocols are private to the step that owns them."""
    for path in TRANS_NOVEL_DIR.rglob("*.py"):
        if STEPS_DIR in path.parents:
            continue
        for module in _imported_modules(path):
            assert not _matches(module, ("wenyi_core.steps.agents",)), f"{path}: {module}"


def test_engine_is_independent_of_formats_and_the_book_workflow():
    """Formats own both ends; nothing between them may know a reader, writer or book store."""
    forbidden = ("wenyi_core.formats", "wenyi_core.pipeline", "wenyi_core.storage")
    paths = [*STEPS_DIR.rglob("*.py"), *TEXT_DIR.rglob("*.py")]
    assert len(paths) > 20, "The engine boundary must inspect real modules"
    paths += [TRANS_NOVEL_DIR / name for name in ("project.py", "concurrency.py")]
    for path in (*paths, TRANS_NOVEL_DIR / "llm" / "connection.py"):
        for module in _imported_modules(path):
            # A glossary may live in any store that keeps the port; the port holds no state.
            if module == "wenyi_core.storage" or _matches(module, ("wenyi_core.storage.protocol",)):
                continue
            assert not _matches(module, forbidden), f"{path}: {module}"


def test_builtin_formats_do_not_need_the_book_workflow():
    used = _modules_after("from wenyi_core import read, write")
    assert "wenyi_core.formats.documents" in used
    assert not {module for module in used if _matches(module, ("wenyi_core.pipeline",))}


def test_public_names_resolve():
    import wenyi_core

    assert set(wenyi_core._EXPORTS) == set(wenyi_core.__all__) <= set(dir(wenyi_core))
    for name in wenyi_core.__all__:
        # A submodule sharing a public name would replace it once imported.
        assert not isinstance(getattr(wenyi_core, name), type(wenyi_core)), name
        assert not (TRANS_NOVEL_DIR / name).exists(), name


def _modules_after(statement: str) -> set[str]:
    script = f"import sys; {statement}; print(*sys.modules)"
    completed = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    )
    return set(completed.stdout.split())


def test_the_engine_loads_no_document_parser_and_costs_nothing_until_used():
    used = _modules_after(
        "import wenyi_core as wy;"
        "[getattr(wy, name) for name in wy.__all__ if name not in "
        "('read', 'write', 'PdfBridge', 'BookResult', 'BookWorkflow')]"
    )
    assert "wenyi_core.steps.translator" in used
    unwanted = ("lxml", "bs4", "pypdf", "wenyi_core.pipeline", "wenyi_core.formats")
    assert not {module for module in used if _matches(module, unwanted)}
    assert "wenyi_core.steps" not in _modules_after("import wenyi_core.errors")
