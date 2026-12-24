# Frontend development

Web and Desktop mount one shared interface, `@wenyi/ui`, and supply their own platform
services. This page is the contract for that interface: package boundaries, the shell and
its routes, data loading, errors, dialogs, styling, localization, accessibility and the checks
both hosts must pass. Host setup lives in [Web development](web.md) and
[Desktop development](desktop.md); token values in [Design tokens](design-tokens.md).

## Shared package and hosts

`packages/ui/src` owns the application. `apps/web/src` and `apps/desktop/frontend/src` are
hosts: each configures the platform services, creates the `QueryClient`, imports
`@wenyi/ui/styles.css`, calls `initTheme()` and renders `DocumentLanguage` and `App`.
Hosts import only the subpaths listed under `exports` in
[`packages/ui/package.json`](../../packages/ui/package.json), such as `./app`, `./platform`,
`./primitives`, `./settings`, `./connections`, `./theme` and `./i18n`.

The package depends on React, React Query and `@wenyi/shared-schema` only. There is no
utility-CSS framework, component kit, router or icon library; icons are drawn by `UiIcon`.
Inside the package:

| Folder | Holds |
| --- | --- |
| `App.tsx` | Registration only: shell layout, route switch, dialogs and the progress subscription |
| `components/<Name>/` | One control per folder: `<Name>.tsx` and the stylesheet it imports |
| `pages/<View>/` | The six project views and the global settings page |
| `hooks/` | Logic shared across controls: data, routing, progress, theme, hover intent |
| `model/` | Page types derived from the shared schema, plus pure derivations and formatters |
| `api/`, `lib/` | The HTTP client, request timeouts and error decoding |
| `i18n/`, `styles/`, `platform/` | Message catalogs, the global stylesheets and the host contract |

A control does one job; a second responsibility becomes another control or a hook. Put
calculations (progress, durations, diffs, layout geometry) in exported pure functions with
Vitest cases beside them, and expose behaviour state to CSS through `data-*` or ARIA
attributes driven by React state.

### Platform contract

A host calls `configurePlatform()` once before rendering; `platform()` throws when it was
not called, so there is no implicit browser fallback. The
[contract](../../packages/ui/src/platform/contracts.ts) has these parts:

- **Transport:** `request`, `download` (a native host returns the saved path, or null when
  the picker is cancelled), `apiBase` and `setAuthToken`.
- **Progress:** `connectProgress`, `authenticateProgress` and `progressInterval`, which
  chooses polling intervals depending on whether a socket is connected.
- **Activity:** whether the window is in the foreground. Desktop reports hidden windows so
  background refreshes stop and resume with a reconciliation.
- **Preferences:** `wenyi.locale`, `wenyi.lastProject`, `wenyi.theme` and
  `wenyi.pref.<name>`. They hold presentation choices only, never credentials or project data.
- **Source drop:** `bindSourceDrop` attaches file dropping to the create-project zone.
- **Optional capabilities:** native features. The Web host provides none.

| Capability | Desktop provides | Shared UI shows |
| --- | --- | --- |
| `window` | Frameless window keys on Windows and Linux | Titlebar and window keys |
| `library` | Folder picker, location check, project import | Folder choice and **Import existing project** in the create dialog |
| `generalSettings` | Interface zoom and notification rows | Extra rows in the General settings section |
| `credentials` | Key vault field and connection cards | Desktop connection cards instead of environment-variable names |
| `externalCredentials` | MinerU key row | Row in the PDF section |
| `plugins` | BabelDOC plugin panel and licence | Second card in the PDF section |
| `diagnostics`, `updates` | Diagnostics and About panels, render-failure hook | Their own settings sections; export key on the failure screen |
| `saveExport` | Save picker before an export is queued | **Generate and save…** instead of a browser download |

Shared code must not import an app or `@tauri-apps/*`, inspect native globals, or call
`fetch`, `new WebSocket`, `localStorage` or `sessionStorage`. When a capability is absent,
leave its control out rather than showing a broken or disabled one. The Web build must
contain no native bootstrap, IPC or credential code. For an API change, keep backend schemas,
`@wenyi/shared-schema` (`pnpm gen:schema`, `pnpm check:schema`), `model/types.ts` and
`api/client.ts` in step.

## Shell and routes

The shell is drawn by [`App.tsx`](../../packages/ui/src/App.tsx):

- **Titlebar:** `AppTitlebar` (emblem, wordmark and drag region) and `WindowControls`. It
  renders only when `capabilities.window` exists, which leaves Web and macOS without it.
- **Sidebar:** project rows with status-coloured icons and a `⋯` menu (**Export**,
  **Configure**, **Delete**), a **Create project** row at the end and **Settings** at the
  foot. The list polls every 5 seconds while any project runs. Rows whose folder is
  unavailable are dimmed and cannot be opened.
- **Project sheet:** `ProjectBar` (project identity, the status key with phase details and
  the task action, a three-phase progress strip on its lower edge, the `ViewSwitch` tabs)
  above one view. `NoProjectView` appears when no project exists.

Only the active view is mounted, keyed by project ID, so switching projects starts each view
fresh. The URL holds no project ID: the selection is the `wenyi.lastProject` preference,
reconciled against the project list.

| Hash | View |
| --- | --- |
| `#/overview` | Usage, run time and model calls; also the fallback for unknown hashes |
| `#/workbench/:ci` | Continuous reader for chapter `ci` (the index is optional) |
| `#/library/:tab` | `terms` (default), `style` or `summary` |
| `#/export` | Export form and history |
| `#/events` | Event log |
| `#/config` | Project configuration |
| `#/settings/:section` | One global settings section; `#/settings` opens General |

[`useRoute.ts`](../../packages/ui/src/hooks/useRoute.ts) parses and builds these hashes and
keeps older ones working (`#/glossary`, `#/style`, `#/review`, `#/proofreading/:ci`,
`#/contents`, `#/library/synopsis`). To add a view, extend `ViewName`, the parser, the
`ViewSwitch` tabs when it is a project view, the switch in `App.tsx` and the window titles
in `useDocumentTitle`.

The overview ships with the shell; every other view, including settings, is a `lazy()`
import. Inside the sheet's error boundary, `Suspense` wraps only the view, never the project
bar. Its fallback is an empty `.view` with `aria-busy="true"`, so the titlebar, sidebar, project
bar and focused tab stay in place while a chunk loads. Do not add `Suspense` above the shell.

### Global settings

**Settings** at the sidebar foot replaces the project sidebar with `SettingsSidebar`, whose
**Back** key returns to the last project route. The section list, its order and icons live
in [`sections.ts`](../../packages/ui/src/components/SettingsSidebar/sections.ts):

| Section | Contents |
| --- | --- |
| `general` | Interface language, theme, host rows and the export defaults |
| `providers` | Models & connections |
| `defaults` | Stage models |
| `workflow` | Workflow switches and review revision rounds |
| `pdf` | PDF parser, plus the MinerU key and BabelDOC plugin where the host has them |
| `advanced` | The global YAML editor |
| `diagnostics`, `updates` | Host sections, listed only when the capability exists |

`#/settings/mineru` and `#/settings/plugins` open `pdf`; an unknown section, or one the host
does not offer, opens `general`. `SettingsView` renders every section as a `settings-group`
and hides the inactive ones without unmounting them, so form state survives a section
change. Its `h1` is the section name, so the first card's whole head is hidden and later
cards read as subheadings.

Build every section, host panels included, from
[`SettingsSection.tsx`](../../packages/ui/src/pages/Settings/SettingsSection.tsx): one card per
group of settings, and one row per setting with its label, live value or limit on the left and
its controls on the right. Use small buttons. A refresh key, version or action belongs in the
row it concerns, never in the first card's head. Progress, confirmations and failures go below
the row at full width.

API keys on the page use Desktop's
[`KeyEntry`](../../apps/desktop/frontend/src/KeyEntry.tsx). A key is written only on Enter or
with the submit key, not while typing or on leaving the field. A refused key stays in the field
with the reason so it can be sent again, and a typed key blocks installing an update. A stored
key appears only as configured, and focus returns to the key's own row after a save, removal or
cancel.

Controls and the Advanced YAML editor [save
themselves](#autosave) as two separate drafts; while one of them is unsaved the other is
locked, and a notice in the forms links to Advanced. Connections save from their dialog.

## Data loading

Read server data with `useAsync(key, loader, { enabled, refetchInterval })` from
[`useAsync.ts`](../../packages/ui/src/hooks/useAsync.ts). The loader receives an abort
signal. `loading` is true only before the first answer for that key; a refresh keeps the
data on screen and sets `fetching`. Hosts set a 5-second stale time, one retry and no
refetch on focus.

Query keys name the topic, then the project, then any detail: `["projects"]`,
`["project", pid]`, `["workflow", pid]`, `["stats", pid]`, `["chapters", pid]`,
`["chapter-window", pid, ci, …]`, `["segment-history", pid, ci, si]`, `["terms", pid, …]`,
`["conflicts", pid]`, `["analysis", pid]`, `["exports", pid]`, `["events", pid, …]`,
`["review-runs", pid]`, `["chapter-issues", pid, ci]` and `["config", pid]`; global reads use
`["global-config"]`, `["capabilities"]` and `["templates"]`. After a write, refresh exactly the
keys it changes with `useInvalidate()`, which matches by prefix. Never show one project's
data, progress or editable state under another; deleting a project removes its cached queries.

### Live progress

`App` mounts one `ProgressSubscription` for the selected project. It is the only code that
turns socket frames into refreshes and the only owner of run polling:

- While a run is active it polls the project, workflow and chapters at
  `platform().progressInterval(connected, fallback)`.
- Batch frames are coalesced into one refresh per 500 ms. State, final and error frames,
  reconnects and the end of a run refresh every topic at once.
- A frame from another project is ignored; a frame from a run the client has not read yet
  re-reads the project and workflow first.
- On the first connection the socket snapshot is only compared with the finished HTTP reads;
  it never replaces them.
- Sixty seconds of silence closes and reconnects the socket. A background window keeps the
  subscription but skips refreshes until the host reports the foreground again.

Live frames are cached under `["progress", pid]` and read with `useLiveProgress`. Do not open
another socket or polling loop for run state; use `useProgressInterval` for a value frames
do not repeat.

`useWorkflow(pid)` combines the saved workflow with live frames into the three phases, the
current stage, the run's error and `busy`. It only reads, so any component may call it.
While `busy`, disable or explain every write the backend refuses with `project_busy`:
paragraph and title edits, glossary changes, style and summary edits, project configuration,
review runs and deletion. Reading, copying and exporting stay available.
`useTaskControl(pid)` is the single start, pause and resume control used by the status key
and the overview's task key.

### Autosave

Edits have no save button. Every editable value goes through `useAutosave` in
[`useAutosave.ts`](../../packages/ui/src/hooks/useAutosave.ts), and `AutosaveNote` shows its
status, failure and conflict. Only dialogs keep a confirm key.

| `pause` | Used for | Saves |
| --- | --- | --- |
| `0` | Switches, selects and other form controls | At once |
| `PROSE_PAUSE_MS` (5 s) | Translations, style and summaries | After typing stops, on leaving the field and on Ctrl/⌘+Enter |
| `null` | YAML and chapter titles | On leaving the field; Enter also saves a title |

Keep the prose pause long: the backend adds a revision and an event for every saved paragraph.

- Leaving a field, closing its editor or switching views saves it. A write in flight finishes
  after its editor is gone and continues with whatever was typed meanwhile; writes of one
  value never overlap.
- A failed or conflicting save is `held`: the draft stays for the next visit until the user
  retries, chooses or discards it, and a toast reports it if the editor has gone. Mark the
  place of a held draft with `useHeldDraft`. A `project_busy` refusal retries by itself.
- Drafts live in memory for the session, never in browser storage. `useUnsavedGuard` asks
  before the window closes, and deleting a project calls `forgetDrafts`.
- Pass `loaded: false` while `saved` is a stand-in, so a kept draft is not compared with it.

### Concurrent edits

| Write | Guard | On conflict |
| --- | --- | --- |
| Paragraph translation | `expected_target`; `null` (untranslated) differs from `""` | Keep the draft; offer the latest text or keep the draft |
| Chapter title | `expected_title_translated` | Keep the draft; offer the latest title or keep the draft |
| Global settings | `revision` (`settings_conflict`) | Reload, lay the changed fields on top and save again; ask when both changed the same field or the YAML |
| Project configuration | None on the server; compared with the values last read | Same as global settings |
| Style and summaries | Re-read before saving, change only edited fields; writes of one project are queued | Keep the draft; offer the latest text or keep the draft |

Never overwrite another writer's change silently.

## Errors and notices

- Turn every failure into text with `errorMessage(error, t)` from
  [`error-codes.ts`](../../packages/ui/src/lib/error-codes.ts). Known API codes get the
  interface's own wording and unknown ones keep the server message. Never render raw
  objects or tracebacks.
- Show read failures inline with `ErrorNotice` (`role="alert"`, optional retry) in the region
  that failed, next to any data still held.
- During a write started by a `Button`, set its `busy`. A failed write keeps the user's input
  for a retry; a successful one refreshes the affected queries.
- `toast.success`, `toast.info`, `toast.warning` and `toast.error` feed the single
  `ToastHost` at the bottom of the window, shown for 1, 5, 10 and 10 seconds. A toast
  complements an inline error; it does not replace one that a form needs.
- `SheetErrorBoundary` confines render failures, including failed chunk loads, to the sheet,
  so the titlebar and sidebar keep working. It resets on a view or project change and
  offers **Reload**, because React caches a rejected lazy import. It notifies
  `diagnostics.reportRenderFailure()` without error text and shows the host's diagnostic
  export when there is one. Host sections in Settings have their own boundary.
  Ordinary retries never call `location.reload()`.

## Continuous chapter reader

The workbench reads a chapter in 32-paragraph blocks through
[`useChapterWindows.ts`](../../packages/ui/src/hooks/useChapterWindows.ts). Only blocks near
the viewport are read and mounted. Runs of unmounted blocks collapse into spacers sized from
measured or estimated heights, so the scrollbar spans the whole chapter, and the topmost
visible paragraph anchors scrolling while blocks above it load. Blocks out of view for
30 seconds are dropped from the cache.

Source text is read once per block. During a run, targets refresh through the
revision-conditional updates endpoint (at most 256 paragraphs per request) every 3 seconds,
once more when the run ends and when the window returns to the foreground. A patch applies
only if its previous revision still matches the cached paragraph. Before preparation the
reader shows parsed source blocks, cached separately from saved ones.

Review locations load the block around the paragraph, scroll to it and focus it; the hash
names only the chapter. Paragraphs carry the project's source and target languages in
`lang`, not the interface locale, and are selectable through `data-reader-text`. Browser
find and select-all cannot reach unmounted paragraphs. Open drafts are kept apart from the
cache, and the open paragraph and a jump target keep their blocks mounted.

## Dialogs, panels and focus

[`Dialog`](../../packages/ui/src/components/Dialog/Dialog.tsx) wraps the native `<dialog>`
opened with `showModal()`:

- It needs a title and accepts a description, footer and width.
- `initialFocus` picks the first focused control. On close, focus returns to the control
  that opened the dialog, or to `returnFocus()` when that control is gone (a deleted
  project's row, for example).
- `closeDisabled` holds the dialog open during a write: the close key, Escape and backdrop
  clicks do nothing.
- The body scrolls inside the maximum height so the footer stays reachable. The backdrop
  uses a 2px blur.

`Select` draws its own listbox and portals it into the nearest `<dialog>`, or the body
outside one, so it stays above the modal's top layer. Floating panels, menus and hover
popovers close on Escape and return focus. `useHoverIntent` gives hover popovers a
160 ms grace period to cross the gap between a key and its panel.

## Styling

Styles are plain CSS in four layers, loaded in this order:

1. [`tokens.css`](../../packages/ui/src/styles/tokens.css) defines every value; see
   [Design tokens](design-tokens.md).
2. `base.css` holds the reset, shell geometry, focus policy, drawn checkboxes and radios,
   scrollbars and selection rules.
3. `ui.css` holds the shared recipes: `.button` and its variants, `.icon-button`, `.link`,
   `.input`, `.textarea`, `.card`, the `.ov-usage` card family, `.badge`, `.tabs`, `.table`,
   `.progress`, `.disclosure`, `.dialog`, `.notice`, `.empty-state`, `.toast`, the `.view`
   frame and `.bevel`.
4. Each component's stylesheet sits beside it and is imported only by that component.
   Desktop-only panels use `apps/desktop/frontend/src/desktop.css` with the same tokens.

Rules:

- Use readable block, element and modifier names (`.project-status__tip`, `.button--sm`)
  and keep a component's existing prefix. Do not add utility classes or a central `App.css`.
- Express state with `aria-*` and `data-*` attributes set from React state, not CSS-only
  states such as `:hover` that freeze during drags.
- Read tokens for colours, radii, shadows, sizes and durations. Inline `style` is for runtime
  values only: progress widths, computed positions and dialog widths.
- Every view root is `.view`: it fills the sheet under the project bar, does not scroll and
  anchors floating layers. Content scrolls in `.view-scroll` (document flow) or `.view-fill`
  (cards that scroll inside). Views with floating tool keys add `.view--tools`, which keeps
  `--tool-gutter` clear on both sides.
- Raised keys add `.bevel` for the 1px top highlight. Tune it with `--bevel-alpha` and
  `--bevel-color`; keys that toggle keep the class and rest at alpha 0, so the highlight
  never flashes in.
- The brand ink and glow appear only in the focus ring, text selection, active indicators
  and the accent badge. Everything else stays neutral.
- Pointer focus is quiet. Keyboard focus adds the 1px `--focus-ring` to the control's own
  shadow.
- Text selection is opt-in. Inputs, textareas, `[data-reader-text]`, `[data-selectable]`
  and alerts are selectable; mark other values users copy with `data-selectable`.
- Each stylesheet that animates also stops its animations and transitions under
  `prefers-reduced-motion: reduce`.

### Theme

[`useTheme.ts`](../../packages/ui/src/hooks/useTheme.ts) stores `light` (the default), `dark`
or `system` in `wenyi.theme` and toggles `.dark` and `color-scheme` on `<html>`; `system`
follows `prefers-color-scheme`. Each host's `index.html` repeats that decision in an inline
script before the first paint and paints the canvas `#f8f8f8` or `#161616`. Keep those two
colours, `useTheme`'s window backdrops and `--background` in step. With `capabilities.window`,
the theme also sets the native window backdrop so resizing never exposes another colour.
Translucent Desktop windows boot with a transparent canvas (`.booting`); `revealThemeShell()`
removes it after the shell's first frame. The [Desktop window](desktop.md#window-chrome)
section describes the native side.

## Localization

Messages live in `packages/ui/src/i18n/locales/en/<area>.ts`, with the same modules under
`zh-CN/`. The areas are `shell`, `overview`, `eventLog`, `workbench`, `library`,
`exportView`, `projectConfig` and `globalSettings`, and every key starts with its area name.
`legacy.ts` holds older keys still in use (error codes, backend stage labels, statuses,
operation names); reuse them where the meaning matches, but add new keys to an area.

- Call `useI18n()` in each component that renders text and translate during render;
  `translate()` serves code outside React. Never translate module-level constants at import.
- Translate `aria-label`s and titles as well. Keep the same interpolation names in both
  languages.
- Write secondary text only for what the title and control do not show: a limit, a
  consequence, a reason or a live value. Do not restate a label or name a value's scope.
- The interface locale is separate from the book's languages. User content, backend
  identifiers and server messages are shown as they are.
- Desktop-only panels use the host catalog in `apps/desktop/frontend/src/i18n.ts`.

`catalog.test.ts` checks prefixes, duplicate keys, missing translations and interpolation
names. The [localization README](../../packages/ui/src/i18n/README.md) covers adding a language.

## Accessibility

- Use semantic structure: the titlebar `header`, the labelled sidebar navigation, one
  `main` project sheet and meaningful heading levels.
- `ViewSwitch` and other tab sets use `role="tablist"`/`"tab"` with `aria-selected` and a
  roving tab stop; arrow keys move between tabs.
- Floating tool keys sit in a labelled `role="toolbar"`. Icon-only keys carry an
  `aria-label` and a matching `title`.
- Progress and loading regions use `role="status"` (with `aria-busy` while loading);
  failures use `role="alert"`.
- Tests locate controls by role and accessible name, and state through `aria-*` or
  `data-*` attributes, never by class names or DOM nesting.

## Validation in both hosts

Use Node 26 LTS and the pnpm 9 release pinned in the root
[`package.json`](../../package.json) (`packageManager`). Node 26 does not bundle Corepack, so
install pnpm separately before `pnpm install --frozen-lockfile`. Install Playwright Chromium
with `pnpm -C apps/web exec playwright install chromium` if it is missing. Both apps
type-check with TypeScript 7; the repository root and `packages/ui` stay on TypeScript 5
because `openapi-typescript` and the source checks use its compiler API.

From the repository root:

```bash
pnpm -C packages/ui typecheck
pnpm -C packages/ui test
pnpm -C apps/web typecheck
pnpm -C apps/desktop/frontend typecheck
pnpm -C apps/web build
pnpm -C apps/desktop/frontend build
pnpm test:frontend-boundaries
pnpm -C apps/web test:e2e
pnpm -C apps/desktop/frontend test:e2e
pnpm check:tokens
git diff --check
```

`pnpm -C packages/ui test` runs the Vitest unit tests under jsdom. Both builds must come
before `pnpm test:frontend-boundaries`: the [boundary suites](../../packages/ui/tests)
inspect source and build output, including the rule that every production JavaScript chunk
stays within 500 kB. Split a chunk rather than raising that limit. Run the affected E2E specs
for a scoped change and both full suites for shell or routing changes. The Playwright
configurations start Vite on ports 4173 (Web) and 4174 (Desktop). The Desktop suite mocks
native IPC and does not launch Tauri. `PLAYWRIGHT_CHROMIUM_EXECUTABLE` selects an installed
browser, `PLAYWRIGHT_WORKERS` sets concurrency and `PLAYWRIGHT_PERF=1` adds the performance
projects.

For each affected view, check:

- A failed write keeps the form for a retry, and closing a dialog returns focus to its
  opener.
- During a run, refused writes are disabled or explained while reading and export still work.
- Switching projects never shows the previous project's data, and a background refresh
  keeps the content on screen.
- English and Chinese, light and dark themes, keyboard use and reduced motion all work.
- Desktop shows the titlebar and window keys only where `capabilities.window` exists; Web
  shows neither.

Browser checks do not establish native WebView behaviour, system dialogs or packaged
platform acceptance; see [Desktop development](desktop.md#cross-platform-style-walkthrough).
