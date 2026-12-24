# Frontend platform split verification

The Web and Desktop entries configure the same `PlatformServices` contract
(`packages/ui/src/platform/contracts.ts`) before mounting the shared hash-routed
app (`@wenyi/ui/app`). Native IPC, the runtime bootstrap gate, window chrome,
credential storage, native saving and the Desktop settings sections (zoom,
notifications, MinerU, BabelDOC, diagnostics, updates) are Desktop-only modules
handed to the shared UI as capabilities. The Web build rejects all of them in its
actual output.

## What the boundary suites assert

`pnpm test:frontend-boundaries` runs `packages/ui/tests/*.test.mjs` with
`node --test`. Build both hosts first: the bundle checks read `dist/`.

| Suite | Rule |
| --- | --- |
| `platform-boundaries` | Shared source never contains native markers, `localStorage`/`sessionStorage`, `fetch`, `WebSocket`, `@tauri-apps/*` or host/test imports. Module names stay distinct case-insensitively. Web `dist` has no native markers and no sandbox; Desktop `dist` has its adapters and no mock platform. Each lazy view of `App.tsx` stays its own chunk in both builds. |
| `public-surface` | Hosts import shared UI only through explicit `package.json` exports. `model/types.ts` and `platform/contracts.ts` are type-only. E2E helpers in `tests/e2e` and the sandbox fixtures never sniff the host or import an app; host specs open the app through those helpers, never import the other host, and each host registers the shared proofreading benchmark. |
| `routing-rules` | `<Suspense>` appears only in App's view gates, `HostBoundary` and the provider dialog's credential slot, and App's gates never wrap the shell (titlebar, sidebars, project bar). Every `lazy()` has a gate or a warm-up, and Desktop warms its credential chunks. `VIEWS` in `hooks/useRoute.ts`, the six `ViewSwitch` tabs and App's branches agree; the settings sidebar lists every `SETTINGS_SECTIONS` id and `SettingsView` mounts each one. Lazy views are page modules nobody imports statically. |
| `style-guardrails` | Component CSS reads tokens for colours, radii and durations (only `styles/tokens.css` holds literals; loop periods of infinite animations are exempt), never transitions `all`, and has no Tailwind directives. Scripts use plain class-name strings: no `cn()`/`clsx`, no Tailwind utilities that no stylesheet defines, no literal colours, no fixed inline layout values. Known violations sit in a `BASELINE` list that may only shrink. No Tailwind/PostCSS config or dependency returns. |
| `bundle-size` | Every production chunk of both hosts stays within Vite's 500 kB warning limit. |
| `error-decoding` | HTTP and socket failures decode into one error envelope with localized copy and deadlines. |

## Commands

Run from the repository root:

```sh
pnpm install --frozen-lockfile
pnpm -C apps/web typecheck && pnpm -C apps/web typecheck:tests
pnpm -C apps/desktop/frontend typecheck && pnpm -C apps/desktop/frontend typecheck:tests
pnpm test:frontend-unit
pnpm -C apps/web build && pnpm -C apps/desktop/frontend build
pnpm test:frontend-boundaries
pnpm -C apps/web test:e2e
pnpm -C apps/desktop/frontend test:e2e
# Nightly benchmark (single worker); PERF_PARAGRAPHS defaults to 20000.
PLAYWRIGHT_PERF=1 pnpm -C apps/web test:e2e --project=performance --no-deps
PLAYWRIGHT_PERF=1 pnpm -C apps/desktop/frontend test:e2e --project=desktop-performance --no-deps
```

Set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to use a system Chromium instead of the
Playwright download.

## E2E layout

- `packages/ui/sandbox/fixtures.ts` is the one fixture table. `fakeApi(page,
  overrides, apiOrigin)` answers `/api/*` (Web) or the Desktop service origin,
  applies writes so a reload sees them, and records every request.
- `packages/ui/tests/e2e/app.ts` opens the app for either host (`openApp`) and
  holds the role-based locators the specs share.
- `apps/web/tests/*.spec.ts` cover the shared behaviour on the Web host.
- `apps/desktop/frontend/tests/desktop.ts` installs the native globals and a
  recording `__TAURI_INTERNALS__`; the Desktop specs cover the bootstrap gate,
  window keys, native export, the Desktop settings sections and foreground
  reconciliation.
- `packages/ui/tests/e2e/proofreading-performance.ts` is the shared benchmark that
  both hosts register; their playwright configs run it only with
  `PLAYWRIGHT_PERF=1`.
