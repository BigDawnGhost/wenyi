# Architecture and module boundaries

This page maps the current owners and dependency boundaries. For user-visible
translation behavior, read the [pipeline guide](../guide/pipeline.md); for state,
checkpoints and recovery, read the [pipeline contracts](pipeline.md).

## Dependency direction

```text
CLI / Web / Desktop
  → pipeline/            the built-in workflow, which imports wenyi_core like any other program
    → import wenyi_core
      → steps/           public model steps → steps/agents/ → llm/
      → formats/         readers and writers
      → text/            units, rich text, positions and token counts
    → glossary/ review/ storage/ llm/ i18n/    records and services of a saved book
      → models/ files/   data types and file helpers without dependencies
```

Core does not import CLI or HTTP frameworks. The orchestrator assembles services
and owns routing and lock scopes; it does not call domain functions directly or
own thread pools. Pipeline services call models through the
[public engine steps](#engine), never through `steps/agents/`. Agents do not depend on
pipeline orchestration or concrete state stores. `formats/` depends on neither steps nor
LLM clients nor the pipeline.
BabelDOC remains an external HTTP service, not an AGPL dependency of Core.

<a id="content-editing"></a>

## Content editing and format boundaries

The CLI runs and monitors the built-in translation workflow. The Python SDK is where
developers and agents compose custom operations. A new SDK method does not imply a
new CLI command. The editor skill explains when to use each surface and when to ask
for approval; neither the skill nor a script is an authorization boundary.

| Owner | Responsibility |
|---|---|
| `Unit` and `RichText` | Represent one logical item and its original and optional translated text. Spans and placeholders keep their identity. A model batch, a saved continuation slice and an XML node are not editing units. |
| Content editor | Search, inspect neighboring units, compare paired text, select occurrences and preview immutable changes. Accept caller-created units without a file, project, model or storage dependency. Never interpret `Unit.meta` or format-owned span and placeholder data. |
| Format adapter | Extract units and keep the mapping back to physical locations. Own structural changes, fidelity checks and file output. EPUB navigation, anchors and XML tails belong here, not in the editor. |
| Saved project | Bind edits to a source and revision, protect the original, and own glossary changes, Review evidence, history, restoration and separately approved publication. In-memory editing alone must not create a project. |

**Translation and editing can have different views of the same content.** A translator
may reuse one answer for identical headings. An editor must be able to change one
occurrence without also changing a page title, a navigation label or another heading.
Adapters must keep those identities distinct, even if the text matches. Do not change
translation extraction or cache identity to accommodate editing.

Identify each change by its location in the pinned input, source or target side,
original half-open character range, expected text and replacement. Resolve the whole
batch against that input. Reject stale or overlapping changes, protected objects and
ambiguous mappings before writing anything. A pending translation (`None`) is not an
empty translation. Co-occurrence in a unit is evidence, not proof of word alignment.

**Acceptance test:** the same content-editing function must work on units from EPUB,
DOCX, plain text and a caller-defined format without branching on the format. Test
each adapter's write-back separately. Editing extracted units does not promise
lossless source-file rewriting for every format.

<a id="engine"></a>

## Translation engine

`import wenyi_core` is a public API for writing other translation workflows. The
[Python SDK documentation](../sdk/index.md) describes its use;
this section owns its internal rules. `packages/core/tests/test_architecture_boundaries.py`
checks them.

| Part | Modules in `wenyi_core/` |
|---|---|
| Public names | `__init__.py`, which lists every name and the module that defines it |
| Text and units | `text/units.py`, `text/richtext.py`; `text/markers.py` carries placeholders through a request, and `text/alignment/` defines positions in immutable text |
| Entry point | `engine.py`: one object for models, languages and prompts, with a method for each task. It combines the parts below and adds nothing that they cannot do alone. |
| Model steps | `steps/`, one module per public class or family; `steps/base.py` constructs them and `steps/customization.py` holds prompt choices |
| Prompts and reply protocols | `steps/agents/`, private to the steps |
| Resumable state | `project.py` |
| Models and concurrency | `llm/connection.py` turns names and `Model` settings into the routing configuration of the applications; `llm/providers/function.py` gives a caller's function the same retries, limits and accounting as a built-in provider. `concurrency.py` runs requests in parallel. |
| Built-in formats | `formats/documents.py`, on top of `formats/ingest/`, `formats/assemble/`, `formats/markup/` and `formats/pdf_bridge/`; `formats/book_export.py` writes saved book state with the same writers |
| Built-in workflow | `pipeline/`; `pipeline/workflow.py` wraps it for library users, with the choices in `pipeline/customization.py` |

- **The import path is the API, the directory is not.** Outside programs import names from
  `wenyi_core`. Modules may move as long as `__init__.py` follows. A directory or module
  must not share its name with a public name, because importing it would replace that name.
- **Formats own both ends.** A format extracts ordered `Unit`s and writes them back. The
  engine never interprets `Unit.meta` or the data of spans and placeholders. `steps/`,
  `text/` and `project.py` do not import `formats/`, the pipeline or book storage; the
  storage protocol is the only exception. `engine.py` connects both sides: it reads a document
  when asked to and hands the project a function that writes it.
- **`formats/documents.py` is a format like any other.** It exchanges nothing but units with
  the engine. A new workflow must not need to know which format it translates.
- **The pipeline has no privileges.** It imports `wenyi_core` absolutely, as an outside
  program does, and uses relative imports only within itself. Model steps come from the
  package root. Besides them it may import the packages any workflow with saved state needs:
  configuration, errors, events, files, glossary, language resources, LLM clients, models,
  Review records, storage, text and timing. A test copies the directory under another name
  and expects the same requests and the same book.
- **What still connects saved book state to readers and writers** is listed by name in
  `PIPELINE_FORMAT_IMPORTS`. That list may only shrink: when the pipeline needs more, give
  outside workflows the same ability.
- **Only `pipeline/workflow.py` and the applications know the orchestrator.** Custom wording
  becomes part of the frozen language plans (`i18n/policy/overrides.py`), so that caches and
  saved policies identify it.
- **Importing the package stays cheap.** `wenyi_core/__init__.py` resolves public names on
  first use, because importing any submodule runs that file. Using the engine without
  `read`, `write` or `BookExport` loads no document parser.

Every model step derives from `ModelStep` in `steps/base.py`. A subclass names the agents it
creates and the prompt templates that receive `instructions`. It accepts a replacement
`system` prompt only if it also names a fixed output contract, which is stored in
`i18n/data/shared/*_contract.txt` and appended to that prompt. The public constructor
builds a private `Config` from two languages. The pipeline uses `from_config`, which shares
the run's configuration and frozen language policies, and the text-level methods of the
same class, so both paths share prompts, reply checks and recovery.

Put a change that improves a model task into the step or its agent, where both kinds of
workflow benefit. Put checkpoints, events and book-specific decisions into the pipeline.
`engine.TASKS` maps each method name to its step, prompts and operations, so that `models=` and
`prompts=` need no internal names. Add a task there when the engine gets a new method.
Clients of the engine route unregistered operation names to the translation model, so that callers
can label their own requests; workflows built from configuration still reject them. API keys may be
passed to `Model`, because the caller owns them; they stay in memory and never reach configuration,
project files, events or logs.
A project file of the engine is not book state. No application reads or migrates it.

## Responsibility map

Core paths below are relative to `packages/core/wenyi_core/`; app and package paths
are relative to the repository root.

| Area | Owner |
|---|---|
| Entry points | `packages/cli/wenyi_cli/cli.py` assembles the CLI; `commands/` registers commands with an invocation context. Web entry points live in `apps/api/wenyi_api/`; the local Desktop entry point lives in `apps/desktop/backend/wenyi_desktop/`. |
| HTTP applications | `packages/backend/wenyi_backend/` owns shared routes, schemas, application services and platform ports. Each app and worker receives its own backend context; platform adapters supply persistence, task scheduling, credentials and telemetry. |
| Backend execution | `packages/backend/wenyi_backend/execution/` separates typed requests, workflow lifecycle, domain operations and export coordination. `bindings.py` supplies explicit project/job ports and existing platform services; `wenyi_backend/workers/tasks.py` retains stable scheduler entry points. |
| User interface | `packages/ui/` owns shared pages, components and translations. `apps/web/` and `apps/desktop/frontend/` provide independent entries and platform services. Only Desktop includes native import/save and credential adapters. |
| Pipeline layout | `pipeline/` groups modules by sub-stage: `run/` (runtime, usage checkpoint, language policies), `prepare/` (source parsing, prescans, book synthesis), `translate/` (batches, terminology, titles, context, precision), `annotate/` (EPUB annotations, DOCX styles), `review/`, `autofix/` and `finalize/`. |
| Pipeline routing | `pipeline/orchestrator.py` stays at the top of the package and assembles services, owns routing and lock scopes; domain work stays in the services. |
| Source preparation | `pipeline/prepare/input_preparation.py` owns model-free parsing, source/config identity and source snapshots; CLI `parse`, Backend previews and `PreparationService` share it. `packages/backend/wenyi_backend/source_view.py` projects uninitialized source chapters read-only; `pipeline/prepare/preparation.py` coordinates initialization and commits the manifest last. |
| Book understanding | `pipeline/prepare/book_understanding.py` owns chapter digests, whole-book synopsis, stable-order concurrency and resumable caches. It receives the `Analyst` step, configuration and usage explicitly, not the whole Runtime. |
| Runtime and accounting | `pipeline/run/runtime.py` assembles the client and the shared model steps (`Analyst`, `Translator`, `Polisher`, `Reviewer`, `TermExtractor`, `Aligner`) and binds language/timing. `pipeline/run/runtime_usage.py` owns the single usage checkpoint and recoverable book/Review publication through consumer-sized ledger protocols. |
| Translation | `pipeline/translate/translation.py` coordinates translation: `translate_chapter` goes through the batches, and small methods resume, plan, translate and finish them. `translation_batch.py` returns explicit batch results; `title_translation.py` handles titles. |
| Whole-book review | `pipeline/review/review_workflow.py` coordinates sessions; `review_checkpoint.py`, `review_rounds.py`, `review_chunks.py`, and `review_results.py` separate recovery, decisions, execution, and result handling. |
| Autofix | `pipeline/autofix/review_autofix.py` coordinates the separate publication service; `autofix_candidates.py`, `autofix_plan.py`, and `autofix_publish.py` separate candidates, the recoverable index, and writes to formal translations. |
| Agents | `steps/agents/` implements the prompts and reply protocols behind the [public steps](#engine), the only modules that create agents. `review/` provides shared evidence, types, and run artifacts without depending on pipeline orchestration. |
| EPUB / HTML | `formats/markup/` defines the annotation and segment state contracts, and its `placements.py` records where annotations and DOCX styles landed in a translation; `models/contexts.py` projects saved annotations into references for a model, and `text/ruby.py` owns the ruby notation. `packages/core/rust/` owns EPUB parsing, template backfill, source edits and EPUB 3 package generation. Python HTML handling and cross-format adapters remain in `formats/ingest/` and `formats/assemble/`. |
| DOCX | `formats/markup/docx_styles.py` owns pure style policy; DOCX readers and writers own parsing and document emission. |
| Persistence | Domain services use `storage/protocol.py`. CLI uses `storage/file.py`; Desktop injects `storage/sqlite.py` for each project directory resolved through its catalog's registered library location; Web injects `apps/api/wenyi_api/storage_pg.py` for PostgreSQL state. |
| Settings reconstruction | `config_rebuild.py` validates saved fields against the current Core schema; `packages/backend/wenyi_backend/config_rebuild.py` applies global/project scope. Each platform owns backup and replacement. |
| CLI file migration | `storage/file_migrations.py` owns explicit local-ledger discovery, validation, exact-byte backups, run locking and atomic publication. CLI handles arguments/presentation; this does not discover Web/Desktop state. |

## Platform ports

Web and Desktop share behavior, not project state or infrastructure. Web uses PostgreSQL
and Redis/Arq; Desktop owns a SQLite catalog, per-project SQLite stores, and a local runner.
Desktop does not read or migrate CLI/Web state. The shared backend does not import platform
packages, and the shared UI receives native capabilities rather than importing an app.
The Web Docker image installs only Web and shared runtime dependencies; the Desktop
sidecar is built in a separate environment without PostgreSQL, Redis, or Arq libraries.

Every app, worker and thread callback retains its own backend context. HTTP routes and
scheduler/composition bindings resolve that context; `routers/dependencies.py` binds HTTP
requests to explicit service inputs. Execution, project, job-admission and source-view
services do not discover dependencies through ambient context or dynamic DAL forwarding.
Admission and compensation are complete port operations with platform-owned transactions.

UI hosts use explicit `@wenyi/ui` exports and configure platform services before mounting.
Shared schema generation is offline and does not start production services. See
[frontend conventions](frontend.md) for imports, routes, loading and cross-host tests, and
[Web development](web.md) for schema generation and transport contracts.

Application diagnostics belong to Desktop. Shared components provide optional observation
hooks, not a global logging backend. Collection, privacy filtering and native publication
are covered in [Desktop development](desktop.md); user instructions live in the
[Desktop guide](../guide/desktop.md#diagnostics-and-feedback).

## Storage boundary

Domain services persist through `Storage` and `ArtifactStorage`, not by opening local
SQLite databases or writing file-backed state directly. Artifact keys are run-relative,
use `/` on every platform and support bounded prefix queries. `storage/run_store.py`
owns the file-backed ledger; it does not import pipeline services. File adapters expose
explicit members rather than forwarding arbitrary attributes to the ledger.

The `Storage` properties `run_dir`, `source_dir` and `reviews_dir` remain a compatibility
gap for path-based consumers. They are not permission for new domain-level filesystem
writes. Prefer identity-based storage operations for new work; changing an existing path
consumer requires coordinated adapter and contract-test changes. Do not assume every
adapter supports file-specific helpers outside the declared protocol.

The creator of a per-operation Storage instance closes it on success and failure.
Read routes use explicit close scopes; runners register cleanup immediately after each
resource acquisition, including failures while starting telemetry.

Translation startup reads progress, evidence and source text in a single chapter pass.
The optional `ChapterSnapshotReader` supplies manifest entries and bodies in inventory
order from one snapshot. Other stores use `pending_chapters()` and the ordinary chapter
reader. Execution follows the pending order; evidence and the corpus follow numeric
chapter order even when only one chapter is selected. Release the snapshot before
writing events or calling a model, and reload current state for each publication.

<a id="locks-backend"></a>

### Cross-process file locks

Local stores serialize workflow-critical sections with cross-process advisory file
locks (`packages/core/wenyi_core/storage/locks.py`). Two interchangeable backends
satisfy one contract (`packages/core/tests/test_locks_contract.py`): the optional
`wenyi-locks` native library loaded through ctypes and a pure-Python fallback.
The backend is probed once per process:

- `WENYI_LOCKS_BACKEND` selects `auto` (default), `rust` or `python`. `auto` and
  `rust` prefer the native library; `python` always uses the fallback. Unknown
  values raise `ValueError`.
- `WENYI_LOCKS_LIB` names an explicit shared library (`wenyi_locks.dll`,
  `libwenyi_locks.dylib` or `libwenyi_locks.so`) and is tried first; if it fails
  to load, the override is ignored with an error log and the search continues.
  Without it the loader probes the PyInstaller bundle directory,
  `$CARGO_TARGET_DIR/{release,debug}` and the repository-root
  `target/{release,debug}` — native crates share the root Cargo workspace, so a
  checkout build is found without an override.
- `WENYI_LOCKS_MODE` decides what a failed native load means: `warn` (default)
  logs one warning naming the tried paths and keeps the Python fallback, `error`
  fails lock acquisition with those reasons, and `silent` keeps the fallback
  without the warning. Unknown values raise `ValueError`.

Build the library with `cargo build -p wenyi-locks` (or `--release`); how release
packaging bundles it is described in [Desktop releases](releasing.md).

### Saved settings reconstruction

Reconstruction is separate from book-state or ledger migration. It runs when CLI
configuration is loaded and when each Web repository or Desktop catalog starts.
The pure reconstruction functions preserve valid supplied fields, discard invalid
ones, and validate the resulting effective configuration without aliasing retired
names. Unsupported default templates and invalid saved strategies reset to current
defaults instead of being interpreted on read. New setting writes use strict validation.

CLI takes a per-file upgrade lock, rechecks the current bytes, publishes an exact
content-addressed backup, then atomically replaces the YAML. Web and Desktop
insert the original document and discarded paths into `configuration_backups`
in the same transaction as the replacement. A null `project_id` identifies global
settings, including their revision and default-template metadata; a project ID
identifies a backup containing that project's `config` and `strategy`.
Unchanged documents produce no writes.
Backup or replacement failure preserves the original document; each project's
transaction is independent, so a later failure does not undo earlier upgrades.

Web uses the settings advisory lock and project row locks. Desktop uses short
catalog write transactions, with no credential access, model requests or filesystem
work inside them. Neither path modifies project state, usage or frozen jobs.
Backup locations and user-visible fallback behavior are documented in the
[configuration reference](../reference/configuration.md#saved-settings-reconstruction).

## Execution and publication

The supervisor claims a durable run before starting its writer, so a duplicate
delivery cannot stop or replace that writer. The project run lock covers recovery and
domain work. Before unlocking, the writer records its outcome on the running job.
After exit, the supervisor commits job and project status in one catalog transaction,
updating the project only for its latest workflow. This does not require opening
the project directory. Recovery uses the same transaction and honors a recorded outcome. See the
[shared cancellation contract](web.md#workflow-cancellation) for how committed
checkpoints survive a forced stop.

Export coordination holds one export lock through claim, render and publication; rendering
never publishes. The catalog commits the published artifact and its job's successful
status together. Retired history is hidden at that commit; reclaiming its files afterward
cannot change publication status. Render failures and orphan recovery also commit both
statuses together, after checking project and job ownership. A delivery that cannot take
the lock does not publish a failure. Recovery can copy a failed job's original error to its
still-unfinished export under the lock, without rendering again.

Pause admission checks the latest non-export run and active status in one catalog
transaction. Source replacement commits preview-cache invalidation before publishing
the new source reference. A failed invalidation rolls back; an uncertain catalog commit
retains the complete candidate file rather than risking deletion of a published source.
These boundaries do not provide a cross-store transaction or automatic orphan-file cleanup.

Initialization commits the manifest last; publication uses a recoverable index before
changing formal targets. Stable segment identities, consistent export snapshots, and
once-only usage accounting apply across storage backends. Detailed checkpoint, language
policy and prompt-resource rules live in [pipeline development](pipeline.md).

### Native EPUB engine

The crate lives in `packages/core/rust/`. `src/lib.rs` is the PyO3 boundary;
`src/epub/` contains the engine, with `ingest.rs` and `extract.rs` for reading,
`export.rs`, `generate.rs` and `html.rs` for writing, and shared modules for the
archive, DOM, tokenizers, links and worker budget. `edit/` serves
[versioned EPUB edits](versioned-workspaces.md#epub-source-and-translation): it inspects a book,
replaces ranges of the source text and compares two editions.

Core's private PyO3 extension opens the ZIP, reads OPF and NAV/NCX, builds XHTML
trees, extracts paragraphs and notes, and groups them into logical chapters. The
XHTML and tolerant HTML tokenizers both run in Rust. The engine returns the same
chapter, anchor and annotation state consumed by translation and resume.

Template export checks saved anchors and source text against the original resource.
It reuses the in-memory tree for translations, note placement and presentation.
When rendering an original EPUB from a frozen snapshot, the writer consumes one
independent copy of each chapter without caching another in the export view.
Chapters with no saved targets skip translation-only processing, not source validation.
Bilingual export allocates source IDs for all pages before rewriting cross-file
links; it does not serialize and reparse the trees. The writer copies unchanged
members in compressed form and inserts the optional about page in the same pass.
For EPUB-to-HTML export, Rust extracts the rendered bodies and embeds referenced
media using ZIP-only lookup; Python supplies the common HTML shell. For other
source formats, Python supplies rendered chapters and resolved assets to Rust to
generate the EPUB 3 package.

The extension releases the Python GIL. A process-wide admission slot bounds
simultaneous book-sized trees, and an ordered pool of up to six threads processes
books with at least twelve resources. Python still owns storage snapshots, language
policies and atomic replacement; native workers never access application state.

The same extension hosts `text.rs` (plain-text and Markdown sections, paragraphs
and export formatting) and `fb2.rs` (FictionBook XML and resource references).
The Python adapters keep the strict legacy-encoding policy.

`docx/` handles WordprocessingML import and reconstruction, including the package
parts, paragraph and run properties, table merges and list numbering. Python
applies export language policy and supplies one snapshot chapter at a time. Rust
projects style ranges, merges continuations and orders bilingual paragraphs.
`python-docx` is used for independent test fixtures, not by the installed engine.

For standalone HTML with an explicit canonical shell and text-only paragraphs
and headings, `html/ingest.rs` builds chapters, anchors and templates in one pass.
Other inputs retain the tolerant HTML parser and the same persisted identities.
`html.rs` plans prose regions, normalizes annotation offsets, backfills text
and attributes, updates canonical document
shells and rewrites local media references. For canonical HTML, Rust can also
emit both bilingual orders and restore simple annotations with verified offsets.
Complex link rewrites, nested or stale placements and noncanonical inputs use
the Python compatibility renderer.
Large MinerU PDFs are split in a private directory using `pdf/`, with pypdf page
cloning for unsupported page features. Each upload attempt streams from a fresh
file handle, and result ZIPs stream to the private directory rather than buffering
whole archives in memory. The directory needs space for all split PDF chunks
and downloaded ZIPs and is removed when conversion exits. Python reads the
Content List V2 ZIPs in order, closing each archive after reading its JSON and
referenced images and before opening the next. The combined markup and image
resources still accumulate in memory while building `converted.epub`; rendering
does not have a constant memory bound for the whole book.

New runs use the regular EPUB reader and writer. The manifest binds the original
PDF hash and the derived EPUB hash; `fmt` remains `pdf` for the project and its
previews. Template-aware operations use the derived EPUB, not the uploaded
file. Exports never request another conversion from MinerU.

Core reports MinerU failures using local categories and controlled fields, such
as the request stage, HTTP status, retry count, or missing field name. Never
copy service messages, response excerpts, batch IDs, or signed URLs into
exceptions or logs: task history and live progress reuse the error message.
HTTP client traces are suppressed only during MinerU requests. Local guidance,
such as freeing temporary disk space or adding an OCR text layer to an
image-only PDF, remains visible without exposing local paths.

To inspect an existing MinerU result bundle, use the same renderer offline:

```bash
uv run --no-sync wenyi mineru-epub path/to/mineru-result.zip path/to/source.epub
```

The converter uses only Content List V2 and referenced local assets, not the
Markdown or HTML export. It retains the recorded block order, page footnotes,
figures, captions and reference entries, while omitting running page headers,
footers and numbers. It emits MathML with visible equation numbers and uses an
available formula crop when display math cannot be rendered. In mixed prose and
math paragraphs it fills missing spaces next to Latin letters and digits and
uses start alignment to avoid stretching the words before wrapped formulas.
Neither adjustment changes the LaTeX. Code listing text keeps its whitespace;
algorithm prose and captions are translatable, with inline formulas protected.
Generated source editions mark each explicit TOC heading as a logical chapter
boundary, including nested headings. The NAV document is not in the reading
order. This preserves the TOC tree without changing chapter selection for
ordinary EPUBs. Only links present in the JSON are carried over.

PDF layout extraction and fillback remain in the separate BabelDOC bridge. For
image-only detection and bookmarks, Core first inspects the PDF natively; ambiguous
text, named destinations and unusual outlines use a shared pypdf reader. Core
projects translations, row ranges and annotation placements from the same saved
paragraphs. It streams the HTTP response to a private file and uses `pdf/` to
compose bilingual spreads and remap links before atomic publication. Supported page
content is written into the spread itself, so ordinary page text stays visible to
pypdf's layout extractor. The Python composer remains the fallback for unsupported
features such as encrypted inputs or non-link annotations.

## Boundary verification

- Run `packages/core/tests/test_architecture_boundaries.py` for dependency changes and
  `test_orchestrator_contract.py` for pipeline assembly changes.
- For storage changes, also run `test_storage_injection.py` and the affected adapter tests.
- For shared UI changes, verify both hosts and run `pnpm test:frontend-boundaries` after
  both builds. Schema changes need `pnpm check:schema`.

Use the [repository guide](../../AGENTS.md) for the complete safety constraints and the
[contribution guide](../../CONTRIBUTING.md#python-regression-tests) for test commands.
