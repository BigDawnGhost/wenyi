import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { basename, dirname, resolve } from "node:path";
import test from "node:test";
import { files, lazyViews, root, sources } from "./source-contracts.mjs";

const nativeCode = /__TAURI|__WENYI_DESKTOP|isDesktop|native_drop_|native_export_|native_glossary_|native_library_|desktop_update_|desktop_diagnostics_|desktop_interface_zoom|desktop_notifications_|plugin:window\||Desktop updates|桌面端更新|\/desktop\/(?:credentials|external-credentials|plugins)|System credential store|系统凭据库/;
const viewChunks = lazyViews().map((view) => basename(view.module));

test("shared UI cannot import hosts or own platform transports/storage", () => {
  const shared = sources(resolve(root, "packages/ui/src"));
  assert(shared.length > 50, "The boundary check must scan the real shared source tree");
  for (const file of shared) {
    const code = readFileSync(file, "utf8");
    assert(!nativeCode.test(code), `${file} contains a native implementation`);
    assert(!/\b(?:localStorage|sessionStorage)\b|\bfetch\s*\(|new WebSocket\s*\(/.test(code),
      `${file} bypasses injected platform services`);
    for (const match of code.matchAll(/(?:from\s*|import\s*\(\s*)["']([^"']+)["']/g)) {
      const specifier = match[1];
      const target = specifier.startsWith(".") ? resolve(dirname(file), specifier) : specifier;
      assert(!/[/\\]apps[/\\]|@wenyi\/(?:web|desktop)/.test(target), `${file} imports host ${specifier}`);
      assert(!/^@tauri-apps\//.test(specifier), `${file} imports the native runtime ${specifier}`);
      assert(!/[/\\](?:tests|sandbox)[/\\]/.test(target), `${file} imports test support ${specifier}`);
    }
  }
});

test("frontend modules have distinct names on case-insensitive filesystems", () => {
  for (const directory of ["packages/ui/src", "apps/web/src", "apps/desktop/frontend/src"]) {
    const scanned = sources(resolve(root, directory));
    assert(scanned.length > 0, `The module-name check must scan ${directory}`);
    const modules = new Map();
    for (const file of scanned) {
      const key = file.replace(/\.(ts|tsx)$/, "").toLowerCase();
      assert(!modules.has(key), `Case-insensitive module collision: ${modules.get(key)} and ${file}`);
      modules.set(key, file);
    }
  }
});

test("production Web output contains no native bootstrap, IPC or vault UI", () => {
  const artifacts = files(resolve(root, "apps/web/dist"));
  assert(artifacts.some((file) => /wenyi-emblem-.*\.png$/.test(file)), "Web must emit the shared brand asset");
  const outputs = artifacts.filter((file) => /\.(js|html)$/.test(file));
  assert(outputs.length > 5, "Build Web before running bundle assertions");
  for (const file of outputs)
    assert(!nativeCode.test(readFileSync(file, "utf8")), `Native implementation found in ${file}`);
  // The sandbox page is a dev-server tool; a production build never ships it.
  assert(!artifacts.some((file) => /sandbox/i.test(basename(file))), "The sandbox must not reach the Web build");
  for (const view of viewChunks)
    assert(outputs.some((file) => basename(file).startsWith(`${view}-`)), `${view} must remain a lazy chunk`);
});

test("Desktop independently includes the native adapters and keeps views lazy", () => {
  const artifacts = files(resolve(root, "apps/desktop/frontend/dist"));
  assert(artifacts.some((file) => /wenyi-emblem-.*\.png$/.test(file)), "Desktop must emit the shared brand asset");
  const outputs = artifacts.filter((file) => /\.js$/.test(file));
  assert(outputs.length > 5, "Build Desktop before running bundle assertions");
  const code = outputs.map((file) => readFileSync(file, "utf8")).join("\n");
  for (const marker of [
    "__WENYI_DESKTOP", "native_drop_upload", "native_export_save", "native_glossary_save",
    "/desktop/credentials", "desktop_update_status", "plugin:window|", "Desktop updates", "桌面端更新",
  ])
    assert(code.includes(marker), `Desktop is missing ${marker}`);
  // The offline mock platform is dev-only: the production entry prunes it.
  assert(!code.includes("installMockPlatform") && !outputs.some((file) => /mock-platform/.test(basename(file))),
    "The sandbox mock platform must not reach the Desktop build");
  for (const view of viewChunks)
    assert(outputs.some((file) => basename(file).startsWith(`${view}-`)), `${view} must remain a lazy chunk`);
});
