import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import test from "node:test";
import ts from "typescript";
import { lazyViews, parse, root, sources, stringArray } from "./source-contracts.mjs";

const uiSrc = resolve(root, "packages/ui/src");
const app = resolve(uiSrc, "App.tsx");
const frontend = [uiSrc, resolve(root, "apps/web/src"), resolve(root, "apps/desktop/frontend/src")]
  .flatMap((directory) => sources(directory))
  .filter((file) => !/\.test\.tsx?$/.test(file));

// Suspense lives only in these gates: App's view gate, and the slots that hold a host-supplied
// lazy component (settings host sections, the provider dialog's credential field).
const suspenseAllowed = new Set([
  join("packages", "ui", "src", "App.tsx"),
  join("packages", "ui", "src", "pages", "Settings", "HostBoundary.tsx"),
  join("packages", "ui", "src", "components", "ProviderDialog", "ProviderDialog.tsx"),
]);
// What a gate must never wrap: the shell stays painted while a view chunk loads.
const shell = new Set(["AppTitlebar", "ProjectSidebar", "SettingsSidebar", "ProjectBar", "ToastHost", "ProjectActionModals"]);

function jsxName(node) {
  const tag = ts.isJsxElement(node) ? node.openingElement.tagName
    : ts.isJsxSelfClosingElement(node) ? node.tagName : undefined;
  return tag && ts.isIdentifier(tag) ? tag.text : undefined;
}

function suspenseGates(file) {
  const gates = [];
  (function visit(node) {
    if (jsxName(node) === "Suspense") gates.push(node);
    ts.forEachChild(node, visit);
  })(parse(file));
  return gates;
}

function components(node) {
  const names = new Set();
  (function visit(child) {
    const name = jsxName(child);
    if (name) names.add(name);
    ts.forEachChild(child, visit);
  })(node);
  return names;
}

test("Suspense exists only in the view and host-slot gates, never around the shell", () => {
  assert(frontend.length > 80, "The rule must scan the real frontend source tree");
  const offenders = frontend.filter((file) =>
    readFileSync(file, "utf8").includes("<Suspense") && !suspenseAllowed.has(relative(root, file)));
  assert.deepEqual(offenders.map((file) => relative(root, file)), [],
    "Gate a view in App.tsx or a host component through HostBoundary instead");
  const gates = suspenseGates(app);
  assert(gates.length >= 2, "App gates the project views and the settings view");
  const lazy = new Set(lazyViews().map((view) => view.name));
  for (const gate of gates) {
    const inside = components(gate);
    for (const name of inside)
      assert(!shell.has(name), `App's Suspense must not wrap the shell (${name})`);
    assert([...inside].some((name) => lazy.has(name)), "Each App gate must hold a lazy view");
  }
});

test("every lazy chunk is paired with a gate or an explicit warm-up", () => {
  let scanned = 0;
  for (const file of frontend) {
    const code = readFileSync(file, "utf8");
    if (!code.includes("lazy(")) continue;
    scanned++;
    assert(/<Suspense|HostBoundary|void load/.test(code) || /capabilities\s*:/.test(code),
      `${relative(root, file)} uses lazy() without a Suspense gate, a host slot or an explicit "void load…" warm-up`);
  }
  assert(scanned >= 2, "The scan must find App's views and the Desktop host components");
  // The credential chunks are warmed at startup so the settings page never waits on them.
  const desktop = readFileSync(resolve(root, "apps/desktop/frontend/src/platform.ts"), "utf8");
  assert(/for \(const load of \[loadDesktopCredential, loadProviderConnections\]\)\s*void load\(\)/.test(desktop),
    "Desktop must warm its credential chunks at startup");
});

test("the route list, the view tabs and App's views agree", () => {
  const routes = stringArray(resolve(uiSrc, "hooks/useRoute.ts"), "VIEWS");
  assert.equal(new Set(routes).size, routes.length, "route names must be unique");
  const tabs = stringArray(resolve(uiSrc, "components/ViewSwitch/ViewSwitch.tsx"), "VIEWS", "id");
  assert.equal(tabs.length, 6, "the project sheet has six view tabs");
  // Every tab is a route, and the only route without a tab is the global settings page.
  assert.deepEqual(routes.filter((name) => !tabs.includes(name)), ["settings"]);
  assert.deepEqual(tabs.filter((name) => !routes.includes(name)), []);

  // App renders every non-default view by name, and overview is the fallback branch.
  const code = readFileSync(app, "utf8");
  for (const name of routes.filter((entry) => entry !== "overview")) {
    assert(code.includes(`route.name === "${name}"`) || (name === "settings" && code.includes('"settings"')),
      `App must render the ${name} view`);
  }
  assert(code.includes("<OverviewView"), "Overview ships with the shell as the fallback view");
  for (const manifest of ["packages/ui/package.json", "apps/web/package.json", "apps/desktop/frontend/package.json"])
    assert(!readFileSync(resolve(root, manifest), "utf8").includes("react-router"),
      `${manifest}: the shell routes by hash, without a router library`);

  const sections = stringArray(resolve(uiSrc, "hooks/useRoute.ts"), "SETTINGS_SECTIONS");
  const sidebar = stringArray(resolve(uiSrc, "components/SettingsSidebar/sections.ts"), "SECTIONS", "id");
  assert.deepEqual(sidebar, sections, "The settings sidebar lists every addressable section, in order");
  const view = readFileSync(resolve(uiSrc, "pages/Settings/SettingsView.tsx"), "utf8");
  for (const section of sections)
    assert(view.includes(`id="${section}"`), `SettingsView must mount the ${section} section`);
});

test("lazy views live under pages and load from App only", () => {
  const views = lazyViews();
  const modules = new Map(views.map((view) => [view.module, view.name]));
  for (const view of views) {
    assert(relative(uiSrc, view.module).startsWith("pages"), `${view.name} must be a page module`);
    assert(readFileSync(`${view.module}.tsx`, "utf8").includes(`export function ${view.name}`),
      `${view.name} must be exported by name from its module`);
  }
  // A static import of a lazy view anywhere else would pull its chunk into the entry.
  for (const file of frontend.filter((entry) => entry !== app)) {
    for (const statement of parse(file).statements) {
      if (!ts.isImportDeclaration(statement) || statement.importClause?.isTypeOnly) continue;
      const specifier = statement.moduleSpecifier.text;
      if (!specifier.startsWith(".")) continue;
      const target = resolve(dirname(file), specifier).replace(/\.tsx?$/, "");
      assert(!modules.has(target), `${relative(root, file)} statically imports the lazy ${modules.get(target)}`);
    }
  }
});
