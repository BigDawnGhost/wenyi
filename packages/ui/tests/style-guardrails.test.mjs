// Style guardrails for the shared frontend: plain CSS with design tokens
// (docs/development/design-tokens.md#usage-conventions). Component CSS reads a token for every
// colour, radius and duration; only packages/ui/src/styles/tokens.css declares literal values.
// Set STYLE_GUARDRAILS=report to print the violations without failing while a migration is in flight.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join, relative, resolve } from "node:path";
import { files, root } from "./source-contracts.mjs";

const ROOTS = ["packages/ui/src", "apps/web/src", "apps/desktop/frontend/src"].map((dir) => resolve(root, dir));
const TOKENS = join("packages", "ui", "src", "styles", "tokens.css");

/** A colour function whose first argument is a literal channel, not a token. */
const literalColour = /#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(\s*(?!var\(|from\b)[\d.+-]/;
const CSS_RULES = [
  {
    id: "literal-colour",
    test: (line) => literalColour.test(line) || /:\s*(?:white|black)\s*[;!]/.test(line),
    hint: "read a colour token (or oklch(var(--token) / alpha)) instead of a literal colour",
  },
  {
    id: "literal-radius",
    test: (line) => {
      const value = line.match(/\bborder(?:-[a-z]+)*-radius\s*:\s*([^;]+)/)?.[1];
      return value !== undefined && value.split(/\s+/).some((part) => /^[\d.]+(?:px|rem|em)$/.test(part) && !/^0(?:px)?$/.test(part));
    },
    hint: "use a --radius-* token",
  },
  {
    id: "literal-duration",
    // Loop periods of infinite animations (spinners, sweeps) are not motion tokens.
    test: (line) => {
      const value = line.match(/\b(transition(?:-duration|-delay)?|animation(?:-duration)?)\s*:\s*([^;]+)/);
      return Boolean(value && /(?:^|[\s,(])-?[\d.]+m?s\b/.test(value[2]) && !/\binfinite\b/.test(value[2]));
    },
    hint: "use a --duration-* token",
  },
  {
    id: "transition-all",
    test: (line) => /\btransition(?:-property)?\s*:\s*all\b/.test(line),
    hint: "transition transform/opacity/box-shadow/background-color/border-color/color only",
  },
  {
    id: "tailwind-directive",
    test: (line) => /@tailwind\b|@apply\b|\btheme\(/.test(line),
    hint: "plain CSS only: Tailwind is gone",
  },
];

// Tailwind's vocabulary, for class names no stylesheet defines.
const tailwindUtility = /^(?:[a-z-]+:)+\S+$|\[.+\]|^(?:flex|grid|inline-flex|items-\w+|justify-\w+|self-\w+|gap-[\d.]+|gap-[xy]-[\d.]+|space-[xy]-[\d.]+|[pm][xytrbl]?-[\d.]+|-?m[xytrbl]?-[\d.]+|[wh]-(?:[\d./]+|full|screen|auto|px)|(?:min|max)-[wh]-\w+|text-(?:xs|sm|base|lg|[2-9]?xl|left|center|right)|font-(?:thin|light|normal|medium|semibold|bold)|rounded(?:-\w+)?|bg-\w+(?:-\d+)?|border-\w+-\d+|shadow-(?:sm|md|lg|xl)|opacity-\d+|z-\d+|leading-\w+|tracking-\w+|overflow-[xy]?-?\w+|shrink-0|grow|flex-(?:1|col|row|wrap|none)|col-span-\d+|truncate|whitespace-\w+)$/;

const TS_RULES = [
  {
    id: "class-helper",
    test: (line) => /from\s+["'](?:clsx|classnames|tailwind-merge|class-variance-authority)["']|\bcn\(/.test(line),
    hint: "class names are plain strings; there is no cn()/clsx helper",
  },
  {
    id: "literal-colour",
    test: (line) => literalColour.test(line.replace(/\bd="[^"]*"/g, "")),
    hint: "colours come from CSS tokens",
  },
  {
    id: "inline-layout-style",
    // Inline style is reserved for runtime values (dynamic percentages, measured sizes);
    // fixed px/rem/em literals and numeric constants are violations.
    test: (line) => /style=\{\{[^}]*(?:width|height|margin|padding|gap)\s*:\s*(?:"[0-9.]+(?:px|rem|em)"|'[0-9.]+(?:px|rem|em)'|[0-9.]+(?:px|rem|em)?\s*[},])/.test(line),
    hint: "fixed layout values belong in CSS; inline style is for runtime values",
  },
];

/**
 * Known violations, by file and exact line text, waiting for their token. The list only shrinks:
 * a fixed entry that stays listed fails too.
 */
const BASELINE = [
  // A native window backdrop is a hex string the host hands to the OS; it mirrors --background.
  { rule: "literal-colour", file: "packages/ui/src/hooks/useTheme.ts", text: 'const WINDOW_BACKDROPS = { light: "#f8f8f8", dark: "#161616" } as const;' },
  // A 9px legend swatch; the 4px --radius-sm would turn it into a dot.
  { rule: "literal-radius", file: "packages/ui/src/components/UsageChart/UsageChart.css", text: ".usage-legend-line i { display: inline-block; width: 9px; height: 9px; margin-right: var(--space-1); border-radius: 3px; vertical-align: -1px; }" },
];

function definedClasses(stylesheets) {
  const defined = new Set();
  for (const file of stylesheets) {
    const css = readFileSync(file, "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    for (const [, selector] of css.matchAll(/([^{}]+)\{/g))
      for (const [, name] of selector.matchAll(/\.(-?[A-Za-z_][\w-]*)/g)) defined.add(name);
  }
  return defined;
}

function scan() {
  const all = ROOTS.flatMap((dir) => files(dir));
  const stylesheets = all.filter((file) => file.endsWith(".css"));
  const scripts = all.filter((file) => /\.(ts|tsx)$/.test(file) && !/\.test\.tsx?$/.test(file));
  const defined = definedClasses(stylesheets);
  const violations = [];
  const report = (rule, file, index, text) =>
    violations.push({ rule, file: relative(root, file).replaceAll("\\", "/"), line: index + 1, text: text.trim() });
  for (const file of stylesheets) {
    if (relative(root, file) === TOKENS) continue;
    const lines = readFileSync(file, "utf8").replace(/\/\*[\s\S]*?\*\//g, (comment) => comment.replace(/[^\n]/g, " ")).split("\n");
    lines.forEach((line, index) => {
      for (const rule of CSS_RULES) if (rule.test(line)) report(rule.id, file, index, line);
    });
  }
  for (const file of scripts) {
    const lines = readFileSync(file, "utf8").split("\n");
    lines.forEach((line, index) => {
      for (const rule of TS_RULES) if (rule.test(line)) report(rule.id, file, index, line);
      for (const [, list] of line.matchAll(/className=(?:"([^"]+)"|\{"([^"]+)"\})/g))
        for (const name of list.split(/\s+/).filter(Boolean))
          if (!defined.has(name) && tailwindUtility.test(name))
            report("tailwind-utility", file, index, `${name}  ←  ${line}`);
    });
  }
  return { stylesheets: stylesheets.length, scripts: scripts.length, defined: defined.size, violations };
}

function format(violations) {
  return violations.map((v) => `  ${v.rule} | ${v.file}:${v.line} | ${v.text.slice(0, 140)}`).join("\n");
}

test("style guardrails: tokens only, plain class names", () => {
  const { stylesheets, scripts, defined, violations } = scan();
  assert.ok(stylesheets > 40, `expected to scan the component stylesheets, found ${stylesheets}`);
  assert.ok(scripts > 80, `expected to scan the frontend sources, found ${scripts}`);
  assert.ok(defined > 300, `expected the stylesheets to define the class vocabulary, found ${defined}`);
  const key = (v) => `${v.rule}|${v.file}|${v.text}`;
  const known = new Set(BASELINE.map(key));
  const fresh = violations.filter((v) => !known.has(key(v)));
  const found = new Set(violations.map(key));
  const fixed = BASELINE.filter((entry) => !found.has(key(entry)));
  if (process.env.STYLE_GUARDRAILS === "report") {
    if (fresh.length) console.warn(`style guardrails: ${fresh.length} violation(s)\n${format(fresh)}`);
    return;
  }
  assert.equal(fresh.length, 0, `style guardrails: ${fresh.length} violation(s)\n${format(fresh)}`);
  assert.deepEqual(fixed, [], "Remove fixed entries from BASELINE");
});

test("the Tailwind toolchain is gone", () => {
  for (const app of ["apps/web", "apps/desktop/frontend", "packages/ui"]) {
    for (const config of ["tailwind.config.js", "tailwind.config.ts", "postcss.config.js", "postcss.config.cjs"])
      assert(!existsSync(resolve(root, app, config)), `${app}/${config} must not return`);
    const manifest = readFileSync(resolve(root, app, "package.json"), "utf8");
    for (const dependency of ["tailwindcss", "@tailwindcss/", "postcss", "autoprefixer", "tailwind-merge", "clsx"])
      assert(!manifest.includes(`"${dependency}`), `${app}/package.json must not depend on ${dependency}`);
  }
});
