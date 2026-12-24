import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { basename, dirname, resolve } from "node:path";
import test from "node:test";
import ts from "typescript";
import {
  checkHostImport, compilerOptions, imports, parse, publicExports, root, sources, ui,
} from "./source-contracts.mjs";

test("hosts resolve shared UI only through explicit package exports", () => {
  assert(Object.keys(publicExports).length > 5);
  for (const [key, value] of Object.entries(publicExports)) {
    assert(!key.includes("*") && !value.includes("*"), "Public exports must be explicit");
    assert(existsSync(resolve(ui, value)), `Missing export ${key}`);
    assert(!value.includes("/tests/"), "Test support is not a runtime export");
  }
  for (const host of ["apps/web", "apps/desktop/frontend"]) {
    const options = compilerOptions(host);
    assert.deepEqual(options.paths, { "@/*": ["./src/*"] });
    const files = sources(resolve(root, host, "src"));
    assert(files.length > 1, `The import scan must include ${host}`);
    for (const file of files)
      for (const specifier of imports(file)) checkHostImport(file, specifier, options);
    const vite = readFileSync(resolve(root, host, "vite.config.ts"), "utf8");
    assert(!vite.includes('"@wenyi/ui"') && !vite.includes("packages/ui/src"), "Vite must honor package exports");
    // The dev server serves fixture data, but a host build must not depend on
    // test-owned modules: sandbox support is what the mock middleware may use.
    for (const specifier of imports(resolve(root, host, "vite.config.ts")))
      assert(!/(?:^|[\\/])tests[\\/]/.test(
        specifier.startsWith(".") ? resolve(root, host, specifier) : specifier),
        host + " vite.config.ts imports test support: " + specifier);
  }
});

test("the import guard rejects private paths, relative escapes and alias bypasses", () => {
  const file = resolve(root, "apps/web/src/main.tsx");
  const options = compilerOptions("apps/web");
  assert.throws(() => checkHostImport(file, "@wenyi/ui/lib/api", options), /Private UI/);
  assert.throws(() => checkHostImport(file, "../../../packages/ui/src/api/client", options), /Private UI/);
  assert.throws(() => checkHostImport(file, "@private/api/client", {
    ...options, paths: { "@private/*": ["../../packages/ui/src/*"] },
  }), /Private UI/);
  assert.throws(() => checkHostImport(file, "@wenyi/ui/http", {
    ...options, paths: { "@wenyi/ui/http": ["../../packages/ui/src/api/client.ts"] },
  }), /bypasses its public export/);
});

test("shared source is host-alias independent and contract modules stay type-only", () => {
  const files = sources(resolve(ui, "src"));
  assert(files.length > 50);
  for (const file of files)
    assert(!imports(file).some(name => name.startsWith("@/")), `${file} relies on a host alias`);
  const allowed = {
    "model/types.ts": ["@wenyi/shared-schema"],
    "platform/contracts.ts": ["react", "@wenyi/shared-schema", "../model/types"],
  };
  for (const [name, specifiers] of Object.entries(allowed)) {
    const source = parse(resolve(ui, "src", name));
    const declarations = source.statements.filter((statement) =>
      ts.isImportDeclaration(statement) || (ts.isExportDeclaration(statement) && statement.moduleSpecifier));
    assert(declarations.length > 0, `${name} must be scanned`);
    for (const statement of declarations) {
      const typeOnly = ts.isImportDeclaration(statement)
        ? statement.importClause?.isTypeOnly
        : statement.isTypeOnly;
      assert(typeOnly, `${name} imports runtime code`);
      assert(specifiers.includes(statement.moduleSpecifier.text),
        `${name} may only reference ${specifiers.join(", ")}, not ${statement.moduleSpecifier.text}`);
    }
  }
});

test("E2E suites share fixtures and helpers without discovering or crossing hosts", () => {
  const shared = sources(resolve(ui, "tests/e2e"));
  assert(shared.length >= 2, "Scan the shared Playwright helpers");
  for (const file of [...shared, resolve(ui, "sandbox/fixtures.ts")]) {
    const code = readFileSync(file, "utf8");
    // Hosts pass their transport origin and native globals in; shared code never sniffs them.
    assert(!/__WENYI_DESKTOP|__TAURI|(?:info|testInfo)\.project\.name/.test(code),
      `${file} must receive host capabilities instead of discovering a platform`);
    for (const specifier of imports(file)) {
      const target = specifier.startsWith(".") ? resolve(dirname(file), specifier) : specifier;
      assert(!/[/\\]apps[/\\]|@wenyi\/(?:web|desktop)/.test(target), `${file} imports ${specifier}`);
    }
  }
  const sharedHelpers = new Set(shared.map((file) => resolve(file)));
  for (const host of ["apps/web", "apps/desktop/frontend"]) {
    const directory = resolve(root, host, "tests");
    const files = sources(directory);
    const specs = files.filter((file) => file.endsWith(".spec.ts"));
    assert(specs.length >= 5, `${host} must keep its behaviour suites`);
    const options = compilerOptions(host);
    const resolved = (file) => imports(file)
      .map((specifier) => ({
        specifier,
        target: ts.resolveModuleName(specifier, file, options, ts.sys).resolvedModule?.resolvedFileName,
      }));
    // A local helper counts as shared plumbing when it builds on the shared helpers.
    const helpers = new Set(sharedHelpers);
    for (const file of files.filter((entry) => !entry.endsWith(".spec.ts")))
      if (resolved(file).some(({ target }) => target && sharedHelpers.has(resolve(target)))) helpers.add(resolve(file));
    for (const file of files) {
      for (const { specifier, target } of resolved(file)) {
        assert(!specifier.endsWith(".spec"), `${file} side-effect imports a collected suite`);
        if (!target) continue;
        const normalized = target.replaceAll("\\", "/");
        const other = host === "apps/web" ? "/apps/desktop/" : "/apps/web/";
        assert(!normalized.includes(other), `${file} imports the other host: ${specifier}`);
      }
    }
    for (const spec of specs)
      assert(resolved(spec).some(({ target }) => target && helpers.has(resolve(target))),
        `${basename(spec)} must open the app through the shared E2E helpers`);
    // The nightly benchmark: each host registers the shared suite its playwright config selects.
    const benchmark = resolve(directory, "proofreading-performance.spec.ts");
    assert(existsSync(benchmark), `${host} must keep the proofreading benchmark`);
    assert(/\bregisterPerformanceTests\(/.test(readFileSync(benchmark, "utf8")),
      `${host} must register the shared proofreading benchmark`);
    assert(readFileSync(resolve(root, host, "playwright.config.ts"), "utf8").includes("proofreading-performance.spec.ts"));
    assert(!existsSync(resolve(directory, "fixtures.ts")), "Retired fixture forwarding must not return");
  }
  assert(!existsSync(resolve(ui, "src/lib/api.ts")), "Retired API forwarding must not return");
});
