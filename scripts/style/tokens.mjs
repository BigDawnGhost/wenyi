/** Generate/check the bilingual design token pages from packages/ui/src/styles/tokens.css. */
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
const mode = process.argv[2] ?? "--check";
if (!["--check", "--write"].includes(mode)) throw new Error("Use --check or --write.");

const sourcePath = join(root, "packages", "ui", "src", "styles", "tokens.css");
const source = relative(root, sourcePath).replaceAll("\\", "/");
const css = readFileSync(sourcePath, "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const backtick = String.fromCharCode(96);

// Selectors that may declare tokens, with the themes they apply to and their specificity.
// Equal specificity falls back to source order, exactly as the browser cascade does.
const selectors = {
  ":root": { themes: ["light", "dark"], specificity: 1 },
  ".dark": { themes: ["dark"], specificity: 1 },
  ":root:not(.dark)": { themes: ["light"], specificity: 2 },
};

const themes = { light: new Map(), dark: new Map() };
const order = [];
let position = 0;
for (const [, rawSelector, body] of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
  const selector = rawSelector.trim().replace(/\s+/g, " ");
  const declarations = [...body.matchAll(/(--[a-z0-9-]+)\s*:\s*([^;]+);/g)];
  if (declarations.length === 0) continue;
  const scope = selectors[selector];
  if (!scope) throw new Error(`Unsupported token selector "${selector}" in ${source}.`);
  for (const [, name, rawValue] of declarations) {
    const value = rawValue.trim().replace(/\s+/g, " ");
    position += 1;
    if (!order.includes(name)) order.push(name);
    for (const theme of scope.themes) {
      const current = themes[theme].get(name);
      if (!current || scope.specificity >= current.specificity) {
        themes[theme].set(name, { value, specificity: scope.specificity, position });
      }
    }
  }
}

const raw = (theme, name) => themes[theme].get(name)?.value;

/** Substitute var() references with the theme's own values, for channel and radius tables. */
function resolveValue(theme, value, depth = 0) {
  if (depth > 8) throw new Error(`Token reference cycle near ${value} in ${source}.`);
  return value.replace(/var\((--[a-z0-9-]+)\)/g, (match, name) => {
    const target = raw(theme, name);
    return target === undefined ? match : resolveValue(theme, target, depth + 1);
  });
}

const channelPattern = /^\d*\.?\d+ \d*\.?\d+ \d*\.?\d+( \/ \d*\.?\d+)?$/;
// `--bevel-rgb` is an sRGB triplet for rgb(), not an OKLCH channel.
const isChannel = (name) =>
  !name.startsWith("--bevel-") && channelPattern.test(resolveValue("light", raw("light", name) ?? ""));

// Groups in page order; a token belongs to the first group whose rule matches its name.
const groups = [
  { id: "channels", match: isChannel },
  { id: "accents", match: (name) => /^--(theme|selection)-/.test(name) },
  { id: "aliases", match: (name) => /^--(surface|text|line|focus-ring|status|chart-series)(-|$)/.test(name) },
  { id: "typography", match: (name) => /^--(font|leading|tracking|weight)-/.test(name) },
  { id: "spacing", match: (name) => /^--space-/.test(name) },
  { id: "radius", match: (name) => /^--radius(-|$)/.test(name) },
  { id: "elevation", match: (name) => /^--(shadow-(?!reader|rail)|bevel-|danger-ring$)/.test(name) },
  { id: "motion", match: (name) => /^--(duration|ease)-/.test(name) },
  {
    id: "layout",
    match: (name) => /^--(titlebar|control|icon-size|width|max-height|sidebar|shell|view|tool|reading)(-|$)/.test(name),
  },
  { id: "reader", match: (name) => /^--(reader|rail|shadow-reader|shadow-rail)(-|$)/.test(name) },
  { id: "other", match: () => true },
];
const members = Object.fromEntries(groups.map((group) => [group.id, []]));
for (const name of order) members[groups.find((group) => group.match(name)).id].push(name);

function code(text) {
  return backtick + text.replaceAll("|", "\\|") + backtick;
}

function markdownTable(headers, rows) {
  const head = "| " + headers.join(" | ") + " |";
  const divider = "| " + headers.map(() => "---").join(" | ") + " |";
  return [head, divider].concat(rows.map((row) => "| " + row.join(" | ") + " |")).join("\n");
}

const channel = (theme, name) => "oklch(" + resolveValue(theme, raw(theme, name)) + ")";

function themedRows(names, pack, format = (theme, name) => raw(theme, name), roles) {
  return names.map((name) => {
    const light = format("light", name);
    const dark = format("dark", name);
    const row = [code(name), code(light), dark === light ? pack.sameAsLight : code(dark)];
    return roles ? row.concat(roles[name] ?? "") : row;
  });
}

function plainRows(names, roles) {
  return names.map((name) => {
    const row = [code(name), code(raw("light", name))];
    return roles ? row.concat(roles[name] ?? "") : row;
  });
}

function section(pack, id, table) {
  if (members[id].length === 0) return [];
  const text = pack.sections[id];
  return [text.heading, "", ...text.intro, "", table(text), ""];
}

function render(pack) {
  const themed = [pack.column.variable, pack.column.light, pack.column.dark];
  return [
    ...pack.banner, "",
    pack.title, "",
    ...pack.intro, "",
    ...section(pack, "channels", () => markdownTable(themed, themedRows(members.channels, pack, channel))),
    ...section(pack, "accents", () => markdownTable(themed, themedRows(members.accents, pack))),
    ...section(pack, "aliases", () => markdownTable(themed, themedRows(members.aliases, pack))),
    ...section(pack, "typography", () => markdownTable([pack.column.variable, pack.column.value], plainRows(members.typography))),
    ...section(pack, "spacing", () => markdownTable([pack.column.variable, pack.column.value], plainRows(members.spacing))),
    ...section(pack, "radius", () => markdownTable(
      [pack.column.variable, pack.column.value, pack.column.resolved],
      members.radius.map((name) => [code(name), code(raw("light", name)), code(resolveValue("light", raw("light", name)))]),
    )),
    ...section(pack, "elevation", (text) => markdownTable(
      themed.concat(pack.column.role),
      themedRows(members.elevation, pack, undefined, text.roles),
    )),
    ...section(pack, "motion", (text) => markdownTable(
      [pack.column.variable, pack.column.value, pack.column.role],
      plainRows(members.motion, text.roles),
    )),
    ...section(pack, "layout", () => markdownTable([pack.column.variable, pack.column.value], plainRows(members.layout))),
    ...section(pack, "reader", () => markdownTable(themed, themedRows(members.reader, pack))),
    ...section(pack, "other", () => markdownTable(themed, themedRows(members.other, pack))),
    pack.conventions.heading, "", ...pack.conventions.bullets, "",
  ].join("\n");
}

const english = {
  banner: [
    `<!-- Generated by scripts/style/tokens.mjs from ${source}.`,
    "Run pnpm gen:tokens to regenerate; do not edit by hand. -->",
  ],
  title: "# Design tokens",
  intro: [
    `Every colour, length, shadow and timing in the shared UI is a CSS custom property in ${code(source)}.`,
    `${code("base.css")}, the ${code("ui.css")} recipes and each component stylesheet read these variables`,
    "instead of literal values. The light values sit on `:root`; the `.dark` class on `<html>`",
    "overrides some of them, so components switch theme through the tokens they read. This page is",
    "generated from that file, and `pnpm check:tokens` fails when the two drift apart. How styles are",
    "layered and named is covered in [Frontend development](frontend.md#styling).",
  ],
  column: {
    variable: "Variable",
    light: "Light",
    dark: "Dark",
    value: "Value",
    resolved: "Resolved",
    role: "Role",
  },
  sameAsLight: "same",
  sections: {
    channels: {
      heading: "## Theme channels",
      intro: [
        "The base palette is stored as bare OKLCH channels (lightness, chroma, hue, optional `/ alpha`),",
        "so a stylesheet can wrap one as `oklch(var(--card))` or add its own alpha. Status colours come in",
        "surface, foreground and border triplets; `chart-1` to `chart-6` fill charts over `chart-track`.",
        "The dark palette raises chroma at lower lightness so hues keep equal perceived brightness.",
        "References to other tokens are shown resolved.",
      ],
    },
    accents: {
      heading: "## Theme accents",
      intro: [
        "Two brand colours, ink and glow, appear only as small accents: the keyboard focus ring, text",
        "selection, active indicators (current sidebar row, active tabs, the current chapter on the rail)",
        "and the accent badge. The dark theme swaps ink for glow so these marks stay readable.",
      ],
    },
    aliases: {
      heading: "## Semantic colours",
      intro: [
        "Component CSS uses these names rather than the channels: surfaces, text, lines, status",
        "surface/text/line sets and chart series. Most map to a channel and therefore flip with the theme",
        "on their own.",
      ],
    },
    typography: {
      heading: "## Typography",
      intro: [
        "Interface text uses the UI stack; reading text uses the serif stacks for the source and target",
        "columns. Sizes, line heights and letter spacing are fixed px steps.",
      ],
    },
    spacing: {
      heading: "## Spacing",
      intro: ["One 4px scale, with half steps, covers padding, gaps and offsets."],
    },
    radius: {
      heading: "## Radius",
      intro: ["`--radius` is 8px; larger surfaces round more. Pills use `--radius-pill`."],
    },
    elevation: {
      heading: "## Elevation and bevel",
      intro: [
        "Shadows carry structure instead of decorative borders: wells (e0), resting surfaces (e1, e2),",
        "hover lift (e3) and floating layers (e4), plus the raised/pressed pair of physical keys.",
        "Shadows hold depth only; the 1px top highlight is the separate `.bevel` layer, tuned by the",
        "`--bevel-*` variables.",
      ],
      roles: {
        "--shadow-e0": "Wells: inputs, progress tracks",
        "--shadow-e1": "Resting surfaces: cards, the project sheet, active tabs",
        "--shadow-e2": "Raised surfaces and hovered tiles",
        "--shadow-e3": "Hover lift and sticky bars",
        "--shadow-e4": "Floating layers: dialogs, menus, popovers, toasts",
        "--shadow-focus-ring": "Focus halo on the neutral ring colour",
        "--shadow-raised": "Physical key at rest",
        "--shadow-raised-hover": "Physical key under the pointer",
        "--shadow-pressed": "Physical key pressed into the surface",
        "--shadow-input-hover": "Input well on hover and keyboard focus",
        "--shadow-sidebar": "Sidebar edge: hairline plus soft shadow",
        "--bevel-rgb": "Colour of the neutral top highlight",
        "--bevel-alpha": "Strength of the neutral top highlight",
        "--bevel-alpha-soft": "Highlight strength on dark-filled keys",
        "--bevel-size": "Highlight thickness",
        "--bevel-color-danger": "Tinted highlight of the danger key",
        "--danger-ring": "1px same-hue ring around the danger key",
      },
    },
    motion: {
      heading: "## Motion",
      intro: [
        "Hover and press feedback uses the fast step with the standard curve; entrances use the normal",
        "or slow step with the decelerate curve. `prefers-reduced-motion` turns transitions and",
        "entrance animations off.",
      ],
      roles: {
        "--duration-motion-press": "Button press, so the key snaps down",
        "--duration-motion-fast": "Hover, colour and focus changes; the release after a press",
        "--duration-motion-normal": "Standard transitions, overlays and view entrances",
        "--duration-motion-slow": "Large surfaces such as dialogs",
        "--duration-sidebar": "Sidebar transitions",
        "--ease-standard": "General feedback",
        "--ease-decelerate": "Entrances: fast start, soft landing",
        "--ease-accelerate": "Exits: soft start, quick finish",
        "--ease-sidebar": "Sidebar transitions",
      },
    },
    layout: {
      heading: "## Controls and layout",
      intro: [
        "Control heights, icon sizes and the shell geometry: the drawn titlebar, sidebar width, gaps",
        "between the shell cards, view padding, the gutter kept clear for floating tool keys and the",
        "reading column.",
      ],
    },
    reader: {
      heading: "## Reader and chapter rail",
      intro: [
        "The proofreading surface has its own quieter set: the reading backdrop and cards, reading inks",
        "and line heights, and the geometry and motion of the floating chapter rail.",
      ],
    },
    other: {
      heading: "## Other tokens",
      intro: ["Tokens that no group above claims yet. Give them a group in `scripts/style/tokens.mjs`."],
    },
  },
  conventions: {
    heading: "## Usage conventions",
    bullets: [
      "- Read a token for every colour, radius, shadow, size and duration; do not write literal values",
      "  in component CSS or inline styles. Inline `style` is for runtime values only.",
      "- Prefer the semantic colours. Where none fits, wrap a channel as `oklch(var(--token))`, with",
      "  `/ alpha` inside the parentheses for translucency.",
      "- Fixed lengths are px. Viewport units and percentages remain fine for relative sizes.",
      "- Transition only `transform`, `opacity`, `box-shadow`, `background-color`, `border-color` or",
      "  `color`, never `all`, and do not change layout properties on hover, focus or press.",
      "- Dark mode is the `.dark` class; a dark-only adjustment overrides a token under `.dark`",
      "  rather than adding a parallel colour to a component.",
      `- To change a token, edit ${code(source)}, run \`pnpm gen:tokens\` and commit both regenerated`,
      "  pages; CI runs `pnpm check:tokens`.",
    ],
  },
};

const chinese = {
  banner: [
    `<!-- 本页由 scripts/style/tokens.mjs 从 ${source} 生成。`,
    "重新生成请运行 pnpm gen:tokens，请勿手改。 -->",
  ],
  title: "# 设计令牌",
  intro: [
    `共享 UI 中的每个颜色、长度、阴影和时长都是 ${code(source)} 里的 CSS 自定义属性。`,
    `${code("base.css")}、${code("ui.css")} 配方和各组件样式表只读取这些变量，不写字面值。`,
    "亮色取值位于 `:root`；`<html>` 上的 `.dark` 类覆盖其中一部分，组件通过所读取的令牌随主题切换。",
    "本页由该文件生成，两者不一致时 `pnpm check:tokens` 会失败。样式的分层与命名见",
    "[前端开发](frontend.md#样式)。",
  ],
  column: {
    variable: "变量",
    light: "亮色",
    dark: "暗色",
    value: "值",
    resolved: "解析值",
    role: "用途",
  },
  sameAsLight: "同亮色",
  sections: {
    channels: {
      heading: "## 主题通道",
      intro: [
        "基础色板以裸 OKLCH 通道（明度、彩度、色相，可带 `/ alpha`）保存，样式表可写成",
        "`oklch(var(--card))` 或自行附加透明度。状态色按底色、前景、描边三件一组；图表用",
        "`chart-1` 至 `chart-6` 填充，轨道为 `chart-track`。暗色色板在较低明度下提高彩度，",
        "使各色相的感知亮度一致。引用其他令牌的值按解析结果列出。",
      ],
    },
    accents: {
      heading: "## 主题点缀色",
      intro: [
        "墨色与亮黄两种品牌色只作少量点缀：键盘焦点环、文本选区、当前激活指示（侧栏当前行、",
        "激活的 tab、定位条上的当前章节）和强调徽章。暗色主题把墨色换成亮黄，保证这些标记可读。",
      ],
    },
    aliases: {
      heading: "## 语义色",
      intro: [
        "组件 CSS 使用这些名称而不是通道：表面、文字、线条、状态底色/文字/描边和图表序列。",
        "它们大多映射到通道，因此会随主题自动切换。",
      ],
    },
    typography: {
      heading: "## 字体排印",
      intro: ["界面文字使用 UI 字体栈；阅读正文的原文和译文列使用衬线字体栈。字号、行高和字距均为固定 px 级差。"],
    },
    spacing: {
      heading: "## 间距",
      intro: ["统一的 4px 刻度（含半阶）用于内边距、间隙和偏移。"],
    },
    radius: {
      heading: "## 圆角",
      intro: ["`--radius` 为 8px；表面越大，圆角越大。胶囊形使用 `--radius-pill`。"],
    },
    elevation: {
      heading: "## 海拔与高光",
      intro: [
        "阴影取代装饰性描边承担结构：凹井（e0）、静置面（e1、e2）、hover 抬升（e3）与浮层（e4），",
        "以及实体按键的凸起/按下两态。阴影只负责深度；1px 顶部高光是独立的 `.bevel` 层，",
        "由 `--bevel-*` 变量调节。",
      ],
      roles: {
        "--shadow-e0": "凹井：输入框、进度轨道",
        "--shadow-e1": "静置面：卡片、项目纸、激活的 tab",
        "--shadow-e2": "抬起的表面与悬停的磁贴",
        "--shadow-e3": "hover 抬升与吸附栏",
        "--shadow-e4": "浮层：对话框、菜单、弹出层、toast",
        "--shadow-focus-ring": "使用中性环色的焦点光环",
        "--shadow-raised": "实体按键静置态",
        "--shadow-raised-hover": "实体按键悬停态",
        "--shadow-pressed": "实体按键按下态",
        "--shadow-input-hover": "输入框悬停与键盘聚焦",
        "--shadow-sidebar": "侧栏边缘：发丝线加柔影",
        "--bevel-rgb": "中性顶部高光的颜色",
        "--bevel-alpha": "中性顶部高光的强度",
        "--bevel-alpha-soft": "深色实心键上的高光强度",
        "--bevel-size": "高光厚度",
        "--bevel-color-danger": "危险键的同色相高光",
        "--danger-ring": "危险键外侧 1px 同色相描边",
      },
    },
    motion: {
      heading: "## 动效",
      intro: [
        "hover 与按压反馈使用 fast 时长和 standard 曲线；进入动画使用 normal 或 slow 时长和 decelerate",
        "曲线。`prefers-reduced-motion` 会关闭过渡和进入动画。",
      ],
      roles: {
        "--duration-motion-press": "按钮按下，让按键迅速落下",
        "--duration-motion-fast": "hover、颜色与焦点变化，以及按下后的回弹",
        "--duration-motion-normal": "标准过渡、遮罩与视图进入",
        "--duration-motion-slow": "对话框等大面积表面",
        "--duration-sidebar": "侧栏过渡",
        "--ease-standard": "通用反馈",
        "--ease-decelerate": "进入：快出缓收",
        "--ease-accelerate": "退出：缓出快收",
        "--ease-sidebar": "侧栏过渡",
      },
    },
    layout: {
      heading: "## 控件与布局",
      intro: [
        "控件高度、图标尺寸和外壳几何：自绘标题栏、侧栏宽度、外壳卡片间距、视图内边距、",
        "为悬浮工具键预留的避让槽，以及阅读列宽度。",
      ],
    },
    reader: {
      heading: "## 阅读器与章节定位条",
      intro: ["校阅界面有一组更安静的令牌：阅读底色与段落卡片、正文墨色与行高，以及悬浮章节定位条的几何和动效。"],
    },
    other: {
      heading: "## 其他令牌",
      intro: ["尚未归入上述分组的令牌。请在 `scripts/style/tokens.mjs` 中为其指定分组。"],
    },
  },
  conventions: {
    heading: "## 用法约定",
    bullets: [
      "- 颜色、圆角、阴影、尺寸和时长一律读取令牌，组件 CSS 与内联样式不写字面值。",
      "  内联 `style` 只用于运行时数值。",
      "- 优先使用语义色。没有合适的语义色时，把通道写成 `oklch(var(--token))`，需要透明度时在括号内加 `/ alpha`。",
      "- 固定长度使用 px；相对尺寸仍可使用视口单位和百分比。",
      "- 只过渡 `transform`、`opacity`、`box-shadow`、`background-color`、`border-color` 或 `color`，",
      "  不使用 `all`；hover、聚焦和按下状态不得改变布局属性。",
      "- 暗色模式基于 `.dark` 类；仅暗色需要的调整在 `.dark` 下覆盖令牌，不在组件中另写一套颜色。",
      `- 修改令牌时编辑 ${code(source)}，运行 \`pnpm gen:tokens\` 并提交再生成的两个页面；`,
      "  CI 运行 `pnpm check:tokens`。",
    ],
  },
};

const targets = [
  { path: join(root, "docs", "development", "design-tokens.md"), content: render(english) },
  { path: join(root, "docs", "zh", "development", "design-tokens.md"), content: render(chinese) },
];

if (mode === "--write") {
  for (const target of targets) {
    writeFileSync(target.path, target.content);
    console.log("Updated " + relative(root, target.path) + " from " + source + ".");
  }
} else {
  const stale = [];
  for (const target of targets) {
    const name = relative(root, target.path);
    let committed = "";
    try {
      committed = readFileSync(target.path, "utf8").replaceAll("\r\n", "\n");
    } catch {
      committed = "";
    }
    if (committed !== target.content) stale.push(name);
    else console.log(name + " matches " + source + ".");
  }
  if (stale.length > 0) {
    throw new Error(stale.join(", ") + " is stale. Run pnpm gen:tokens and review the diff.");
  }
}
