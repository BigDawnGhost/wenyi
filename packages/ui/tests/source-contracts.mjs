import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";

export const root = resolve(dirname(fileURLToPath(import.meta.url)), "../../..");
export const ui = resolve(root, "packages/ui");
export const publicExports = JSON.parse(readFileSync(resolve(ui, "package.json"), "utf8")).exports;

/** Every file under `directory`, recursively. */
export function files(directory) {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) =>
    entry.isDirectory() ? files(resolve(directory, entry.name)) : [resolve(directory, entry.name)],
  );
}

/** TypeScript sources under `directory`. */
export function sources(directory) {
  return files(directory).filter((file) => /\.(ts|tsx)$/.test(file));
}

export function imports(file) {
  return ts.preProcessFile(readFileSync(file, "utf8"), true, true).importedFiles.map(item => item.fileName);
}

export function parse(file) {
  return ts.createSourceFile(file, readFileSync(file, "utf8"), ts.ScriptTarget.Latest, true,
    file.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
}

export function compilerOptions(host) {
  const path = resolve(root, host, "tsconfig.json");
  const config = ts.readConfigFile(path, ts.sys.readFile);
  assert(!config.error, `Cannot read ${path}`);
  return ts.parseJsonConfigFileContent(config.config, ts.sys, dirname(path)).options;
}

export function checkHostImport(file, specifier, options) {
  const exported = specifier.startsWith("@wenyi/ui/");
  const target = ts.resolveModuleName(specifier, file, options, ts.sys).resolvedModule?.resolvedFileName;
  if (exported) {
    const entry = publicExports[`./${specifier.slice("@wenyi/ui/".length)}`];
    assert(entry, `Private UI import: ${specifier}`);
    // CSS is resolved by Vite, not TypeScript. Its exact public export is still checked.
    if (!entry.endsWith(".css")) {
      assert.equal(target && resolve(target), resolve(ui, entry), `${specifier} bypasses its public export`);
    }
  } else if (target) {
    const sharedSource = resolve(ui, "src").replaceAll("\\", "/") + "/";
    const normalized = target.replaceAll("\\", "/");
    assert(!normalized.startsWith(sharedSource), `Private UI import: ${specifier}`);
    assert(!normalized.includes("/tests/"), `Runtime imports test support: ${specifier}`);
    const host = file.replaceAll("\\", "/").includes("/apps/web/") ? "/apps/desktop/" : "/apps/web/";
    assert(!normalized.includes(host), `Cross-host import: ${specifier}`);
  }
}

/**
 * The views App.tsx loads on first visit: `const Name = lazy(() => import("./pages/…"))`. Read from
 * the syntax tree, because importing App would execute React/browser code.
 */
export function lazyViews() {
  const app = resolve(ui, "src/App.tsx");
  const views = [];
  function visit(node) {
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer &&
        ts.isCallExpression(node.initializer) && ts.isIdentifier(node.initializer.expression) &&
        node.initializer.expression.text === "lazy") {
      const targets = [];
      (function findImport(child) {
        if (ts.isCallExpression(child) && child.expression.kind === ts.SyntaxKind.ImportKeyword) {
          assert(ts.isStringLiteral(child.arguments[0]), `${node.name.text} must import a literal module`);
          targets.push(child.arguments[0].text);
        }
        ts.forEachChild(child, findImport);
      })(node.initializer);
      assert.equal(targets.length, 1, `Expected one literal import in ${node.name.text}`);
      views.push({ name: node.name.text, module: resolve(dirname(app), targets[0]) });
    }
    ts.forEachChild(node, visit);
  }
  visit(parse(app));
  assert(views.length >= 5, "The lazy-view scan must find App's view chunks");
  return views;
}

/** The string elements of the array literal `name` declares, or of each object's `key` field. */
export function stringArray(file, name, key) {
  let values;
  (function visit(node) {
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.name.text === name) {
      assert(node.initializer && ts.isArrayLiteralExpression(node.initializer), `${name} must be an array literal`);
      values = node.initializer.elements.map((element) => {
        if (key === undefined) {
          assert(ts.isStringLiteral(element), `${name} must list string literals`);
          return element.text;
        }
        assert(ts.isObjectLiteralExpression(element), `${name} must list object literals`);
        const property = element.properties.find((entry) =>
          ts.isPropertyAssignment(entry) && ts.isIdentifier(entry.name) && entry.name.text === key);
        assert(property && ts.isStringLiteral(property.initializer), `${name} entries need a literal ${key}`);
        return property.initializer.text;
      });
    }
    ts.forEachChild(node, visit);
  })(parse(file));
  assert(values?.length, `${name} was not found in ${file}`);
  return values;
}
