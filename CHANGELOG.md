# Changelog

All notable changes to Wenyi are summarized here, newest release first. Entries
group merged Conventional Commits; keep the Unreleased section current with

    uv run --no-sync python scripts/release/update_changelog.py

When tagging a release, convert that section with ``--version <tag>`` and draft
the bilingual GitHub Release description with the release-notes skill.
Historical releases remain available in the repository's GitHub Releases pages.

## Unreleased
_No changes recorded._

## v1.12.0 - 2026-12-29
- Breaking changes
  - review: set the number of review rounds with one option
- Features
  - core: carry a style around the whole text over to the translation
  - core: find kept text and long styles without a request each
- Bug fixes
  - cli: stop on an unusable language instead of using the default
  - api: allow no cross-origin access by default
  - backend: send server keys only to saved model addresses
  - desktop: format SHA-256 digests with sha2 0.11
  - pdf: adapt to lopdf 0.48 and review the native notices
  - core: bundle the tokenizer vocabulary
- Internal changes
  - review: check the interrupted review exists before resuming
  - desktop: keep transitive windows-sys versions
  - deps: bump the python-minor-and-patch group across 1 directory with 9 updates
  - deps: bump react-dropzone from 14.4.1 to 20.2.3
  - deps-dev: bump @vitejs/plugin-react from 5.2.0 to 6.3.1
  - deps: bump the javascript-minor-and-patch group with 15 updates
  - deps: bump sha2 from 0.10.9 to 0.11.3
  - deps: bump windows-sys from 0.61.2 to 0.101.0
  - deps: bump the rust-workspace-minor-and-patch group with 6 updates
  - deps: bump lopdf from 0.47.0 to 0.48.0 in /packages/core/rust
  - deps: bump the rust-epub-minor-and-patch group

## v1.11.0 - 2026-12-24
- Features
  - cli: read API keys from a .env file beside the configuration
  - sdk: show readings and notes in EPUB sources and protect their prose
  - llm: add opt-in streaming to OpenAI-compatible connections
  - sdk: edit ordered units and bind changes to EPUBs and saved translations
  - i18n: support ISO 639 translation targets in Core and CLI
- Bug fixes
  - sdk: list workspaces by the id and revision that open them
  - sdk: keep every page in the book and name what can be edited
  - sdk: edit a long paragraph saved in slices as one text
  - sdk: make editing plans complete, positioned and easy to correct
  - cli: keep JSON failures readable
  - backend: commit export failures atomically and bound translation storage work
- Performance improvements
  - sdk: publish only the segments that changed
  - sdk: describe only edited paragraphs in the next revision
  - epub: move source editing to the native engine
  - sdk: copy only edited paragraphs and reuse the held revision
- Documentation
  - readme: send agents to the skill repository
  - configuration: show one model for every operation
  - architecture: define content editing around Unit and RichText
- Internal changes
  - cli: move the agent skill to its own repository
  - sdk: join slice texts in a way the type checker accepts
  - core: drop the native file-lock backend

## v1.10.0 - 2026-12-17
- Breaking changes
  - core: sample style from across the body and keep people out of the analysis
  - core: summarize chapters from headings and prose only
  - pipeline: read titles and MinerU caches through shared blocks
  - overview: show book phases and retire chapter-level tasks
- Features
  - core: iterate RichText as flat text runs
  - core: translate SDK titles with the title prompt and batch titles by tokens
  - core: choose the following source text by one rule everywhere
  - core: export saved book state through a public BookExport
- Bug fixes
  - core: give Pyright types it can verify on the building-block branch
  - pipeline: select whole paragraphs through public split and join blocks
  - epub: prefer valid UTF-8 over stale meta charset declarations
- Internal changes
  - core: keep the object schema version with the document model
  - core: record alignment results through one shared PlacementRecord
  - core: keep saved-state PDF checks with the document model
  - pipeline: check writer operation coverage in tests, not at startup
  - core: share one budget packer across every batching path
  - pipeline: track gaps between the workflow and public building blocks

## v1.9.2 - 2026-12-15
- Features
  - i18n: detect and accept any ISO 639 source language
- Bug fixes
  - workflow: keep the run time of writers stopped by a pause
  - desktop: rely on the save picker's overwrite confirmation
- Performance improvements
  - translation: keep body prompt prefixes cacheable across batches
- Documentation
  - name application sidebar entries consistently
- Internal changes
  - workflow: narrow the optional timing ledger for Pyright

## v1.9.1 - 2026-12-13
- Features
  - desktop: size the first window to the screen
  - sdk: keep the pages of a PDF through the BabelDOC bridge
  - desktop: remember window state and reflow zoomed layouts
  - desktop: set up common providers by pasting an API key
  - llm: let model listing verify an API key
- Bug fixes
  - desktop: keep saved window state when no monitor is reported
  - precision: reject replies that repeat a neighbour's translation
  - precision: detect segment-shifted replies and recover failing batches
  - ingest: handle UTF-32 BOMs and wrap invalid UTF-16/32 BOM decode errors
  - desktop: reflow workspace at wider zoomed viewports
- Reverts
  - precision: back out segment-shift detection and batch splitting
- Documentation
  - sdk: document PrecisionOutputError in the error reference

## v1.9.0 - 2026-12-03
- Features
  - sdk: extract terms before a batch is saved
  - core: make wenyi_core a translation engine you can import
- Bug fixes
  - sdk: use every replaced step and show readings consistently
  - ui: keep notification styling with sonner 2
  - llm: classify HTTPX2 failures from the OpenAI SDK
  - epub: reject lxml 6.2.0, which drops XML namespaces
- Documentation
  - site: keep the sidebar consistent and soften its scrollbar
  - sdk: teach consistent names and add a Japanese example
  - site: remove spaces from line breaks in Chinese text
  - use uv for every environment and run command
  - site: keep the GitHub button on the homepage
  - sdk: add a Python SDK section for beginners and developers
  - readme: add QueryOne API sponsor section
  - development: explain the split TypeScript versions
  - make the guides easier to read and refresh the site theme
- Internal changes
  - pdf: pass outline items by keyword for pypdf 7
  - core: review native notices for anyhow 1.0.105
  - deps: bump pypdf from 6.14.2 to 7.2.0
  - deps: bump openai from 2.45.0 to 3.60.0
  - deps: bump the python-minor-and-patch group with 2 updates
  - deps: bump sonner from 1.7.4 to 2.0.8
  - deps: bump @hookform/resolvers from 3.10.0 to 7.0.9
  - deps: bump lucide-react from 0.451.0 to 1.83.0
  - deps-dev: bump typescript from 5.9.3 to 7.0.2
  - deps: bump the javascript-minor-and-patch group with 9 updates
  - deps: bump zip
  - deps: bump anyhow

## v1.8.1 - 2026-11-30
- Bug fixes
  - ui: swap glossary export and import icons
  - prepare: bind chapter digests to their own inference route
  - progress: preserve literal chapter titles across clients
  - desktop: clean up unused IPC error codes
  - prepare: align synopsis generation inputs with digest-matched [target, type, gender] cache snapshot
  - ui: recognise review phases from progress.stage keys
  - cli: render pipeline progress keys in English for terminal and machine output
  - prepare: stabilize book synopsis cache key across resumes
- Documentation
  - move the Read Frog banner to the community section
  - use standalone text links for the documentation
  - streamline bilingual READMEs and illustrate the translation pipeline
  - organize navigation by guide, development and reference

## v1.8.0 - 2026-11-27
- Features
  - desktop: add persistent interface zoom with a keyboard shortcut to reset it
  - desktop: offer explicit offline recovery from the verified snapshot for a pending upgrade when the catalog format is refused
  - cli: point unexpected errors at run state
  - desktop: surface diagnostics without a receiver
  - cli: make log rotation configurable and tag runs
  - cli: publish to a numbered filename if the output already exists and overwrite was not requested
  - cli: report per-format export outcomes
  - core: make wenyi-locks fallback observable and controllable
  - desktop: verify backend version handshake on startup
  - cli: pass structured progress payloads through machine output
  - pdf: retry transient health and fillback failures without replaying uncertain extraction requests
  - epub: use saved translations for book titles, subject tags, and matching page titles in single-language and bilingual exports
  - settings: autosave ordinary settings and test unsaved provider edits in Web and Desktop
  - epub: report unresolved internal references
  - api: version the postgres schema migrations
  - backend: sign queued task payloads
  - llm: inherit omitted project route and budget fields; allow explicit clearing of thinking overrides and fallbacks
  - llm: configure the prompt-byte token estimate divisor, now defaulting to 2.0
  - llm: record max_tokens in usage samples
- Bug fixes
  - workflows: pause queued work immediately and stop running writers before resuming from committed checkpoints
  - storage: keep active temporary files and published artifacts out of initialization cleanup
  - storage: skip damaged JSONL records without losing later checkpoints; explicitly sync glossary checkpoints
  - pdf: publish the BabelDOC extraction cache atomically
  - ui: keep reading and error text selectable without making interface labels selectable
  - core: support long paths on windows
  - assemble: stage docx media through the tmp convention
  - ingest: pass fb2 image alt text through to epub
  - core: default prompt rendering to english
  - ui: give tabs the standard aria pattern
  - ui: raise light theme contrast to wcag aa
  - ui: wire aria attributes into form validation errors
  - desktop: fall back to english for missing translations
  - cli: surface failure reasons in machine receipts
  - cli: fail fast on missing explicit config
  - desktop: guide users away from legacy data layouts
  - desktop: prune upgrade backups with retention limits
  - desktop: preserve keyboard focus when the BabelDOC plugin card loads
  - export: explain orphaned continuation failures
  - storage: validate file artifact keys portably
  - docx: restore source images in exports
  - ingest: report the failing MinerU stage without exposing signed URLs or credentials
  - epub: tolerate continuation-first footnote slices
  - api: fail closed on token requirement parsing
  - epub: rebuild the table of contents hierarchy
  - backend: compare ws tokens as bytes
  - storage: shorten new CLI book paths and recognize verified legacy state directories
  - api: write job admission atomically
  - export: do not reuse a running export that may have captured an older chapter snapshot
  - api: distinguish export editions and preserve successful publications when cleanup must retry
  - native: convert rust panics into python runtime errors
  - api: stop session locks from pinning shared pool connections
  - backend: land failed terminal state on native panics
  - storage: clear stale initialization markers at startup
  - backend: judge live statistics freshness by cache TTL
  - api: roll nested state-lock failures back to a savepoint
  - llm: reject unknown operation flags at registration
  - storage: make file lock reentrancy explicit and waits observable
  - review: persist review usage at chunk checkpoints
  - storage: fail fast on corrupt sqlite state database
  - agents: let budget and config errors escape the fallback path
  - storage: publish chapter and manifest as one atomic commit
  - llm: release failed-request budget and flush usage per batch
- Performance improvements
  - ingest: stream MinerU uploads and downloads and open one result archive at a time
  - storage: write staged chapters in batches
  - export: cache manifests per view session
  - ingest: stream babeldoc paragraphs into chapters
  - export: load chapter views on demand
- Documentation
  - document the bridge retry, fillback, and ledger contracts
  - document the file lock environment switches
  - cli: sync config creation guidance in guide
- Internal changes
  - toolchain: use Node 26 and pin pnpm 9.15.9
  - packaging: enforce matching CLI and Core package versions
  - align core tests with explicit config handling
  - skip workflow checks without git for windows bash
  - desktop: accept task payload kwargs in runtime fakes
  - sync changelog
  - adapt path assertions for long path prefixes
  - add changelog sync tooling
  - run the hardened suite on main pushes
  - ci: pin third-party actions to commit shas
  - add just recipes for common commands
  - ci: add dependabot and pr template
  - fail loud on missing fake llm branches
  - treat core warnings as errors
  - add context to bare assertions
  - unify assertion dialects
  - share one metered fake client
  - distribute pytest workers by book group
  - split the orchestrator suite by scenario
  - replace timed sleeps with event-driven waits
  - frontend: generate third-party notices at build time
  - split the newfeatures misc suite by domain
  - lock workflow key jobs behind a meta test
  - rust: declare and enforce the native msrv
  - extend type checking and report test coverage
  - clean up root temp leftovers and ignore them
  - cache rust builds in release pipelines
  - desktop: make silent exception handling observable
  - add a windows smoke job for python tests
  - deps: mirror the CI node and pnpm versions in engines
  - deps: pin ruff to a single version source
  - backend: fail fast with guidance when test deps are missing
  - core: fail fast when the rust toolchain is missing
  - desktop: register ipc error codes in shared schema
  - backend: share one credential redactor exit
  - glossary: derive term store paths from the slug chain
  - native: add feature-gated panic injection probe
  - book-understanding: shorten digest parametrize ids for Windows env limit
  - routing: read manifest with explicit utf-8 encoding
