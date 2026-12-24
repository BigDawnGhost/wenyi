# Desktop development

This page covers the local engine, native host and their safety contracts.
For installing and using the application, see the [Desktop guide](../guide/desktop.md).
Packaging and upgrades belong in [Releasing](releasing.md); shared UI rules are in
[Frontend development](frontend.md).

## Run from source

Use Python 3.10+, `uv`, the [frontend toolchain](frontend.md#validation-in-both-hosts),
Rust stable and the
[Tauri platform prerequisites](https://v2.tauri.app/start/prerequisites/).
Debian/Ubuntu also needs `libdbus-1-dev` for the native tray availability checks.
These are development requirements; packaged applications carry their Python engine.

From the repository root:

```bash
uv sync --locked --package wenyi-desktop --group dev
pnpm install --frozen-lockfile
pnpm desktop
```

To select a separate application data root:

```bash
pnpm desktop --data-dir /path/to/desktop-test-data
```

**`--data-dir` selects the whole data root**, including catalog, settings, logs,
locks and plugin runtime. It does not move or discover existing projects, and there
is no separate shared catalog behind it. Automated tests should inject a temporary
root, temporary external libraries and fake credential storage: the OS credential
vault is not inside the data root. Never use a real project library as disposable data.

The [launcher](../../scripts/dev/desktop.mjs#L89) resolves the Git version, builds
the UI, then starts the native debug application. It uses the repository's `.venv`
unless `WENYI_DESKTOP_PYTHON` selects an explicit development interpreter. There is
no remote `--url` mode or silent fallback to a Web server. A UI-only Vite server
does not provide a native engine or IPC implementation.

For the default `.venv`, `pnpm desktop` refreshes the Desktop package metadata
only if it no longer matches the checkout, without removing other development
packages. It never edits an interpreter selected with `WENYI_DESKTOP_PYTHON`;
install matching Desktop components there before launching.

Build the frontend before invoking Cargo directly: Tauri embeds its output during
compilation. For example:

```bash
pnpm -C apps/desktop/frontend build
cargo test --locked --manifest-path apps/desktop/Cargo.toml
```

## Platform boundaries and connection identity

| Layer | Responsibility |
| --- | --- |
| Native host | Window/tray lifecycle, workspace activation, owned child process, native file capabilities, diagnostics persistence and application updates |
| Desktop Python adapter | SQLite catalog, project storage, credentials, local task supervision and Desktop-only HTTP endpoints |
| Shared backend | HTTP contracts and application services using explicit repository, storage, telemetry, credential and execution ports |
| Shared Core | Translation and document services through `Storage`/`ArtifactStorage`, without importing Desktop or HTTP code |
| Shared UI | Pages and components using injected platform services, without importing either app |

[Desktop assembly](../../apps/desktop/backend/wenyi_desktop/main.py#L113) creates a
`BackendContext` per application and injects local implementations. Keep that context
bound through HTTP requests, worker entries and thread callbacks. Shared backend
code must not select a platform through process-global flags or import
PostgreSQL/Redis/Arq/keyring adapters. See [Architecture](architecture.md) for the
repository-wide dependency direction.

The engine listens on a random loopback port with a fresh memory-only bearer token.
The host passes the expected PEP 440 distribution version alongside its native
SemVer; the engine checks the full installed version, including prerelease and
local qualifiers, before opening the catalog. A standalone or older launcher
without version information, or a source engine without distribution metadata,
gets a warning instead of a refusal. The
[native process protocol](../../apps/desktop/src/process.rs#L93) validates the
`WENYI_READY` protocol version, port and exact owned child PID before publishing a
connection. The UI waits for readiness; startup failure is not permission to try
another endpoint. Do not persist ports or tokens in project data.

Engine startup overlaps WebView creation after native admission. Readiness and
failure must survive a window that has not loaded yet, and setup failure must
close spawn admission and reap the owned child even before the event loop runs.
The loopback listener uses an explicit TCP protocol and `TCP_NODELAY`; test the
accepted connection, not just an in-process ASGI client.

On Windows, a debug Python override must be an existing executable path, not a
PATH command or wrapper. For a CPython venv, the host starts the base interpreter
with `__PYVENV_LAUNCHER__` so imports retain venv identity while the engine remains
the directly owned child. Packaged sidecars start directly. Never authorize killing
an arbitrary PID from a readiness message.

Credentials belong to the Desktop credential adapter: use the system vault when
available and session memory with explicit degraded-state feedback otherwise.
Never store keys in SQLite, YAML/JSON, browser storage or diagnostics. The
[connection list](../../apps/desktop/frontend/src/ProviderConnections.tsx) is a
Desktop panel injected into the shared page. It checks a key with the free model
listing, registers the connection, then stores the key, and refuses only a key the
provider rejects. An adapter's `list_models` must therefore use an endpoint that
requires the key and report a rejected one as an authentication failure.

The WebView cannot navigate to or open external pages. Key pages open through a native
command that accepts a provider name and looks up a
[fixed address](../../apps/desktop/src/system_open.rs); never pass it a URL. The optional
BabelDOC plugin stays in a separate process and communicates over HTTP; do not add
its AGPL runtime to the main application or Core dependency graph.

## Window chrome

The native host frames the main window in `framed()` in
[`main.rs`](../../apps/desktop/src/main.rs) and publishes the result before any page script
runs, as `window.__WENYI_DESKTOP_FRAME__`:

| Platform | Frame | Window |
| --- | --- | --- |
| Windows | `translucent` | No native decorations; transparent with an Acrylic backdrop |
| Linux | `frameless` | No native decorations; opaque |
| macOS | `native` | Native titlebar and window buttons |

For `translucent` and `frameless`, the [window adapter](../../apps/desktop/frontend/src/window.ts)
provides `capabilities.window`, and the shared UI draws the titlebar: emblem and wordmark on a
`data-tauri-drag-region` (drag to move, double-click to maximize) with minimize,
maximize/restore and close keys at the top right. Close sends the ordinary close request, so
the tray, hide and quit behaviour is the same as for a native close button. macOS gets no
`capabilities.window` and the page draws no window keys.

The `window-chrome` capability in [`tauri.conf.json`](../../apps/desktop/tauri.conf.json)
applies to the main window on Windows and Linux only. It allows dragging, the drag region's
maximize toggle, minimize, toggle-maximize, close, the maximized query and the background
colour, plus listening for resize events. Every other native action remains a trusted Wenyi
command; do not widen this capability for page convenience.

A translucent window boots with a transparent canvas: `index.html` adds `.booting` only for
the `translucent` frame, so the Acrylic backdrop shows while the engine starts.
`revealThemeShell()` removes it after the shell's first frame (or when the startup failure
screen appears) and sets the native background to the theme canvas, so resizing never
exposes the backdrop. Until the shell mounts, the startup placeholder is the drag region.
Linux has no Acrylic or Mica; keep its opaque frame rather than depending on a compositor's
blur.

## Data-root ownership

One selected root owns the application's local data. Platform defaults and manual
backup steps are documented in the [Desktop guide](../guide/desktop-data.md#data-locations-and-backups).

| Location | Ownership and contents |
| --- | --- |
| `<data-root>/catalog.sqlite3` | Project/job catalog, settings and opaque credential references |
| `<data-root>/projects/` | Default library of project SQLite state, originals, parse caches and exports |
| `<data-root>/logs/`, `locks/` | Diagnostics, process admission and activation records |
| `<data-root>/runtime/` | Plugin runtime/sessions and Windows/Linux WebView data |
| `<data-root>/backups/` | Verified in-app upgrade snapshots |
| External project libraries | Explicitly selected local locations, recorded per project in the catalog |

Path names are centralized in the
[Python path module](../../apps/desktop/backend/wenyi_desktop/paths.py#L38) and
[native path module](../../apps/desktop/src/paths.rs#L21). Keep their cross-language
contracts aligned. `workspace` in existing APIs means this selected data root,
not a second storage location. The system credential vault and macOS-managed
WKWebView data remain outside it.

The native host restores UI zoom from `<data-root>/runtime/interface-zoom.json`
before showing the window. Only the supported integer percentages are accepted;
missing or invalid data falls back to 100%. Zoom is independent of project
configuration and network availability. The settings row reads the live WebView
scale. Before persisting a change, the host confirms the scale on the WebView's
UI thread; failed changes do not overwrite the saved preference. The host never
resizes the window for zoom. At larger scales the shared page reflows inside the
project sheet, wrapping rows and narrowing columns, and scrolls inside it when the
width runs out.

The native host also persists the last normal window bounds, maximized state and
full-screen state in `<data-root>/runtime/window-state.json`. It restores them
before showing the window, clamps the size and position to the current monitor
work area, and opens on the nearest display when the saved display is
unavailable. Without valid saved state, the first window is centered on the
primary monitor at 80% of its work-area width and 85% of its height, kept
between 1024 × 600 and 1440 × 960 logical pixels. When a work area cannot hold
the 1024 × 600 minimum, the native minimum is lowered to fit it for that launch.
If no usable monitor is reported, the saved size, maximized and full-screen state
still apply while the platform places the window, so defaults never replace the
saved state. Size is stored in logical pixels and position in physical pixels
when the platform reports it; the minimized state is not saved.
Wayland compositors do not expose or accept a global window position, so size,
maximized and full-screen state are restored while the compositor places the
window. Resize and move writes are trailing-debounced until the window settles,
and identical bounds are not rewritten.

Resolve projects through the
[catalog's project-directory resolver](../../apps/desktop/backend/wenyi_desktop/local_backend.py#L187),
not by concatenating the current root and project ID. Changing the default library
does not move registered projects; a readable directory suffix is not stronger
identity evidence than its project marker.

A project-list read scans each required library once and shares that inventory
only within the read. Duplicate identities, conflicting markers and links still
refuse the affected project. Never reuse this inventory for write admission or
across requests: relocation and new duplicate folders must be detected next time.

The data root and libraries must be on local disks. Network shares and cloud-synced
folders are unsupported because SQLite locks, placeholders and independently copied
WAL files can invalidate consistency. The application does not detect every such location.
[Native layout admission](../../apps/desktop/src/paths.rs#L174) checks the actual
executable directory against the data root, including source/unpacked launches and
`--data-dir`. Path comparison resolves existing ancestors even when the destination
does not yet exist, so directory links and Windows short names cannot hide overlap.

Native single-instance admission happens before the WebView or Python engine is
created. Ownership is per canonical data root, including path aliases, not per
executable/version. A second launch activates the existing window without replacing
its WebView. The native `locks/.desktop-instance.lock` and engine
`locks/.desktop.lock` are separate OS-owned safety checks. Discovery-file existence
is not proof of a live owner; never delete lock files to bypass one.

The [catalog transaction helper](../../apps/desktop/backend/wenyi_desktop/local_backend.py#L159)
uses short SQLite transactions, WAL and a bounded busy timeout. Read-only status
queries read committed snapshots without reserving a writer. Do not hold catalog
write transactions during model requests, vault access, compression or file cleanup.
Domain state remains in each project's injected `SqliteStorage`; the catalog
describes scheduling and registered projects, not translation checkpoint authority.

Requests open short-lived stores, so `LocalBackend` shares one `CheckedDatabases`
between them. The first open of a project database in each process reads the whole
file with `PRAGMA quick_check`, which takes longer for a longer book; later opens read
only the header and schema. A different file at the same path is checked in full again.
When SQLite reports damage during a read or write, the store raises `database_corrupt`
and the next open repeats the full check. Create project stores through
`LocalBackend.storage_for`, or every request pays for the full check again.

## Catalog admission and project import

[Catalog initialization](../../apps/desktop/backend/wenyi_desktop/catalog.py#L12)
checks SQLite `application_id` and `user_version` before application stores add
tables. Only an empty database may be initialized; an unidentified or unsupported
catalog is refused without adopting its records. The current catalog format is 2.

Startup does not scan legacy locations, migrate catalogs, merge old settings or
rebuild an empty catalog from project folders. Selecting a new root starts with an
empty list while older directories remain untouched. Recovery requires a consistent
backup, not automatic rediscovery.

[Explicit project import](../../apps/desktop/backend/wenyi_desktop/project_import.py#L138)
accepts only a deliberately selected current-format project:

- Require a valid `project.json` with `schema_version: 2`, readable saved state and
  one original matching the saved SHA-256. Missing/old markers are not migrated.
- Refuse linked files, deletion markers, duplicate project identities and occupied
  destinations rather than guessing ownership.
- Copy into staging under `<data-root>/projects/`, verify file hashes, then publish
  the directory and catalog row. Remove the selected original only after both
  succeed. Import is not an old-format migration or restoration of the old catalog.

Project databases separately carry `PRAGMA user_version`.
[Schema checks](../../packages/core/wenyi_core/storage/sqlite.py#L384) reject unknown
newer versions for both reads and writes. Keep the catalog entry visible as
unavailable while other projects remain usable. Normal HTTP reads may upgrade an
existing admitted database without creating a missing project; recovery inspection
does not upgrade it. Version 2 repairs compact paragraph counts, including headings
and excluding blank sources; an empty target counts as translated. Manifest,
statistics and Review status share one WAL snapshot. Upgrading schema 0/1 atomically
rebuilds the compact statistics; recovery reads calculate from chapter bodies until
the upgrade, without changing data. Version 3 adds a derived paragraph index inside
the same database. Each chapter is indexed on first use; later seeks use indexed
positions and translation refresh uses segment IDs, without scanning chapter JSON.
Artifact writes update existing indexes in the same transaction, including rollback
and deletion. Chapter artifacts remain authoritative and unchanged by index creation.
The index trades extra disk space and a one-time cold build for bounded warm reads.
Optional event indexes are built on the first upgrade-enabled open without changing
the project schema version or rewriting the ledger. Segment history looks up legacy
edits by chapter and segment; translation looks up glossary checkpoints by chapter.
Recovery can run the same filtered queries without the indexes, but may need to
scan the event ledger.
Schema upgrades never bypass catalog or project-marker admission.

Deletion and recovery share directory ownership rules. Preserve the
[deletion sentinel](../../apps/desktop/backend/wenyi_desktop/local_backend.py#L859):
mark deletion intent, remove owned files, then remove the catalog row. Interrupted
deletion must be retryable; neither startup nor explicit import may resurrect a
directory marked for deletion.

## Concurrent workflows and shutdown

[LocalRuntime](../../apps/desktop/backend/wenyi_desktop/local_runtime.py#L197)
supervises independent parse, preparation, translation and Review workflows
across projects. Durable job/run identity and the configuration
snapshot are recorded before dispatch; rejected admission is compensated.
Conflicting writes to the same project remain mutually exclusive.

Each invocation owns an async supervisor and a
[private writer process](../../apps/desktop/backend/wenyi_desktop/workflow_child.py#L59).
The process opens the admitted catalog and project store and relays progress and
diagnostics to the engine on a private pipe. Session credentials travel only in
the private bootstrap pipe and are never persisted or passed on the command line.
There is no Desktop workflow-count admission cap; this does not promise unlimited
memory, processes, throughput or provider quota. Per-client limits and retry policy
still apply, and shared credentials do not create an account-wide limiter.
Exports retain their separate bounded queue and two consumers; telemetry is bounded.

Runtime ownership spans **accepted/pending, running and cancellation/draining** work,
including supervisors that have not entered the task adapter. A terminal catalog
status alone does not mean the runtime is idle.

1. Register ownership before scheduling; duplicate dispatch of an owned or terminal
   run must not execute it again.
2. Give each run its own client and storage. One run's pause or failure,
   including process launch failure, must not cancel sibling projects.
3. On pause, timeout or shutdown, terminate the owned writer process and
   wait for it to exit, not for a final save. After committing a pause, the
   API wakes the supervisor for that run. The supervisor also checks the
   catalog once so a pause committed before it registered cannot be lost.
   A native shutdown command closes workflow admission and signals the
   writers before the HTTP server drains its connections. See the
   [shared cancellation contract](web.md#workflow-cancellation).
4. Stop admission before draining. Accepted work that has not entered execution
   becomes interrupted/resumable without starting model work; handle cancellation
   before the worker's first instruction as well.
5. Await active writers, supervisors, exports and progress persistence before
   releasing the workspace lock, even if the shutdown caller is cancelled.
   Update admission must also include pending and draining ownership, even when
   catalog rows are already terminal.
6. After a crash, recover orphaned jobs into resumable/error state as appropriate;
   do not automatically restart all interrupted work.

The native host can still terminate an unresponsive engine after its grace period.
A lost supervisor pipe tells the writer to exit. Retain WAL and apply normal
interrupted-run recovery; neither process exit guarantees a final checkpoint.

Hiding/minimizing the window is not shutdown. Background activity suppresses periodic
UI work while leaving the engine and progress subscription alive. Restoring reconciles
saved state without discarding editor drafts; ordinary loss of focus is not minimization.

## Native notification contracts

The notification center owns validation, localization, run deduplication, rate limits,
and startup/shutdown suppression. The platform factory is the sole support decision:
it returns an optional `Sink`; no adapter means no dispatcher or native effects.
Adapters do not import task execution or inspect frontend routes. Windows uses WinRT,
Linux uses freedesktop notifications over the session bus, and macOS uses UserNotifications
with the installed bundle identity. There are no shell commands or click/deep-link handlers.
The native host's macOS minimum is explicitly 10.14 in the base Tauri bundle configuration;
do not advertise 10.13 while linking UserNotifications. Linux desktop-entry and icon hints
follow Tauri's product-name and main-binary naming, not the macOS/Windows application ID.

All `Sink` methods, including cleanup, run serially on one dedicated dispatcher.
Availability and delivery never request permission. D-Bus method calls have a one-second
deadline; macOS settings/delivery callbacks have two-second deadlines. A successful
`show` means **the OS accepted the request**, not that a user saw it. Do not compensate
for focus-mode suppression with another alert. Native failures become typed `Failure`
values; diagnostics retain only their fixed reason codes, never framework error text.
Failure fallback requests attention without showing/focusing the window; Linux/macOS
UI work is queued onto the main thread without waiting for it. Every delivery attempt,
including an unavailable service or permission fallback, consumes the shared rate budget.

The native host owns the single enabled preference in `<data-root>/runtime/notifications.json`,
separate from translation YAML and browser storage. Missing preferences default to enabled;
unreadable or invalid preferences fail closed and expose a generic, retryable settings error.
The host loads the preference before starting the engine. The Desktop-only General settings row
saves immediately through trusted IPC, publishing a same-directory temporary file atomically
before changing the shared flag. The flag is not a dispatcher command, so a full queue cannot
drop a disable request. Queued deliveries and main-thread attention callbacks recheck it;
notifications already accepted by the OS are not recalled.

The frontend queries permission only while notifications are enabled and the engine is ready. On macOS, only the
explicit **Allow notifications** button requests authorization. That IPC uses a separate
blocking worker with a 90-second callback deadline, leaving both the main thread and
notification dispatcher free. Dismissal is not persisted as permission; denial is managed
in system settings. An unbundled macOS development binary reports unavailable instead
of calling UserNotifications with an invalid bundle identity.

Use an isolated bus for the Linux transport test; it must not deliver to the developer's
desktop notification service:

```bash
dbus-run-session -- env WENYI_PRIVATE_NOTIFICATION_BUS=1 cargo test --locked --manifest-path apps/desktop/Cargo.toml private_bus_delivery -- --ignored
```

## Diagnostic contracts

Diagnostics are Desktop-owned, best-effort observations, **not project history, a
usage ledger or a project backup**. Clearing logs must not affect checkpoints,
Review artifacts or accounting. No report is uploaded automatically.

### Safe ingestion and correlation

The [Python projector](../../apps/desktop/backend/wenyi_desktop/diagnostics.py#L135)
and [native validator](../../apps/desktop/src/diagnostics.rs#L216) accept only
registered events, safe enums, bounded numeric fields and opaque identities.
Sanitize before queueing and validate again during export. An allowlisted field
name does not make arbitrary text safe.

Never collect original/translated text, prompts, model responses, glossary/Review
content, credentials, request bodies, raw configuration, raw exception messages,
tracebacks or filesystem paths. Safe failure observations may contain classified
exception/cause types, known OS/SQLite codes and allowlisted application module/line
locations, not exception stringification or traceback dumps. Do not attach arbitrary
stdout/stderr or third-party loggers to the persistent sink.

The native process is the **single file writer**. Python sends bounded
`WENYI_DIAGNOSTIC` frames through the saved stdout pipe. `WENYI_READY` and
`WENYI_FAILED` are separate control frames on that pipe; startup failure carries
only a registered code and the native host supplies the user-facing guidance.
Arbitrary stderr is discarded. Frontend IPC accepts registered event names from
the trusted window, not arbitrary payloads or file-read requests.
Reuse task/run/model-call identities, explicitly propagate context into threads and
reset it after each operation. Desktop generates request/error IDs; caller-supplied
request IDs are not persisted. Export aliases session/project/run/call references.

`task_finished` means the adapter returned, which can include pause; the durable job
is authoritative. An unclean-session marker is not proof of a crash. Forced cleanup
and an observed engine exit must not be mislabeled as the original failure.

### Bounded persistence and export

Normal capture is INFO and above. Temporary detailed capture lasts up to 30 minutes,
can stop early and resets on restart; it never relaxes privacy or changes translation
configuration/cache identity.

Native persistence uses `<data-root>/logs/`. If disk persistence fails, keep a bounded
memory buffer rather than falling back to another platform directory. Files rotate
at 10 MiB or 24 hours; retention uses a 200 MiB limit and removes
owned files last written over seven days ago, protecting active/recently written
files. Foreign files count toward space usage but are never read into reports or
deleted by retention/clear. Logging failure must not block translation or hide its
original error; report dropped/degraded evidence.

[Native diagnostic saving](../../apps/desktop/src/native_export.rs#L351) must:

1. Select and admit the destination, including overwrite confirmation, **before**
   collecting or creating an archive. The save picker owns that confirmation;
   Wenyi does not ask again, and refuses an existing file under a name it
   completed with the format extension. Picker cancellation creates no archive
   or book export task.
2. Read only owned diagnostic files up to complete-line watermarks; reject links and
   unsafe destinations. Compression must not hold project locks or catalog writes.
3. Revalidate safe fields, apply bundle-local aliases and disclose missing sources,
   dropped/malformed records, retained coverage and size omissions.
4. Verify the ZIP, write a same-directory temporary file and publish atomically.
   Cancellation/failure preserves an existing destination; cancellation is not an error.

Current reports select **current launch, last 24 hours or last seven days across the
workspace**. There is no project/run filter or custom time range. Reports contain
`manifest.json`, `report.md`, `system.json` and available per-source JSONL logs;
they do not contain project-event/configuration/usage summaries or copied databases.
The record-selection budget is 20 MiB and final ZIP cap is 25 MiB. A `complete`
manifest means no known collection loss from available sources, not full historical
coverage or a proven root cause.

The [native diagnostic controls](../../apps/desktop/src/diagnostics_ui.rs#L152)
must remain usable without the Python engine or React tree. Export and clear exclude
one another while logging can continue. A completely unlaunchable native executable
cannot export itself.

## Verification

Use temporary data roots and external libraries, fake credential stores/clients and
synchronization barriers, not real books or paid model/parser calls. Cover root
isolation, unsupported catalog refusal, current-format import without startup
discovery, concurrent projects, same-project exclusion, context identity, duplicate
delivery, thread-allocation failure, pending/draining shutdown, pause/resume without
duplicate usage, newer-schema refusal and diagnostic privacy/failure paths.

With the full Python development workspace installed:

```bash
uv run --no-sync pytest -q -n auto --dist loadgroup apps/desktop/backend/tests
uv run --no-sync pytest -q -n auto packages/core/tests/test_architecture_boundaries.py packages/core/tests/test_orchestrator_contract.py packages/core/tests/test_storage_injection.py
uv run --no-sync ruff check apps/desktop/backend
uv run --no-sync ruff format --check apps/desktop/backend
git diff --check
```

State, locking and recovery changes also require the full Python regression suite
and affected shared-backend tests. Include Rust tests for native changes and the
two-host checks from [Frontend development](frontend.md) for shared UI changes.
Diagnostic privacy tests share [Desktop fixtures](../../apps/desktop/diagnostic-fixtures.json#L1).
Browser IPC mocks do not validate packaged dialogs, tray behavior, process ownership
or OS-specific installation; perform that acceptance on each supported target and
report unavailable integration services separately.

## Cross-platform style walkthrough

The packaged targets render with different WebView engines: WebView2 on Windows
(Evergreen, tracks current Chromium), WKWebView on macOS (ships with the OS;
plan for the Safari 15.4 capability level) and WebKitGTK 4.1 on Linux
(distribution-provided; Ubuntu 22.04 and Debian 12 ship 2.36). CI covers the
WebKit engine family through the opt-in `web-webkit` Playwright project
(see [Web development](web.md)); real WebView behaviour still needs a manual
walkthrough on each supported OS after packaging or major style changes, at
roughly 1280×800 and 1920×1080:

- [ ] The main layout fills the window without leaking background and survives
  resize and maximize.
- [ ] On Windows and Linux, dragging the titlebar moves the window, double-clicking
  it maximizes, and the minimize, maximize/restore and close keys work; macOS shows
  its native titlebar and no drawn keys.
- [ ] Dialog overlays keep the 2px backdrop blur, center their content and
  scroll tall bodies inside the maximum height.
- [ ] Native `<dialog>` forms (for example creating a project or adding a term)
  open and close on Esc/Cancel without losing state, and return focus on close.
- [ ] Checkbox and radio controls keep their drawn appearance (checked,
  disabled) in light and dark themes.
- [ ] The focus ring appears for keyboard focus only (`:focus-visible`).
- [ ] Native control colors follow the light/dark theme (`color-scheme`).
- [ ] With `prefers-reduced-motion` enabled, placeholder animations stop.
- [ ] Select popovers stay inside the window edge.

Platform additions:

- Windows/WebView2: the console shows no CSP violations, and the layout holds
  at 125% and 150% system scaling. The window boots over the Acrylic backdrop and
  then switches to the opaque theme canvas without a white flash.
- macOS/WKWebView: disclosure chevrons still rotate.
- Linux/WebKitGTK: the first requests succeed (the timeout/abort path must work
  on this engine family); dialog backdrops still blur — a plain tint means the
  `-webkit-backdrop-filter` prefix went missing from the build; the WebKit-only
  disclosure marker stays hidden.

## Packaged build smoke test

Run once per release against each OS installer (NSIS `.exe`, `.dmg`, AppImage)
built by `pnpm desktop:build`; [Releasing](releasing.md) covers the build
itself.

1. The installer launches, and the first paint shows the runtime placeholder,
   not a white screen.
2. After the engine is ready, repeat the common style walkthrough quickly in
   the packaged app: fonts, viewport layout, window keys, dialogs and theme switching.
3. The first network requests succeed (sign-in, project list); with the network
   cut, the UI reports the request timeout instead of hanging.
4. Native capability styling works: the diagnostics copy button reports
   success/failure, dragged files show the highlight ring, and exports open the
   native save dialog.
5. The update panel shows its manual mode while release signing is not
   configured, instead of reporting an error.
6. The console and diagnostics show no CSP violations and no
   `frontend_render_failed` events.
