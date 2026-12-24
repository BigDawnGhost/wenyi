import type { Page } from "@playwright/test";
import type { desktopComponents } from "@wenyi/shared-schema";
import type { Output } from "../src/model/types";

/**
 * Offline API fixtures shared by the Playwright suites (`fakeApi`), the Vite `MOCK_API`
 * middleware and the in-page mock platform. Every path `packages/ui/src/api/client.ts` calls has
 * an answer here; writes mutate a per-page (or per-sandbox) store so a page that re-reads after a
 * save sees the result, like it would against the real backend.
 */

export const pid = "book-1";
export const project = {
  id: pid,
  name: "Test Book",
  title: "原文",
  fmt: "epub",
  source_lang: "ja",
  target_lang: "en",
  status: "done",
  error: null,
  initialized: true,
  strategy: null,
  created_at: "2026-10-05T08:00:00Z",
  available: true,
  source_changed: false,
  book_title: null,
  chapter_count: 3,
  total_word_count: 24,
  done_chapters: 3,
  source_meta: {},
  output_formats: ["epub", "txt", "html", "markdown", "docx"],
} satisfies Output<"ProjectDetail">;
// Extra projects so sidebar switching and busy rows can be exercised. Their other endpoints
// reuse the book-1 family with the id and name swapped (see `read`).
const projectNames: Record<string, string> = {
  "book-2": "雾谷试译",
  "book-3": "短篇样例",
};
const extraProjects = [
  {
    ...project,
    id: "book-2",
    name: projectNames["book-2"],
    title: "試験稿",
    fmt: "docx",
    source_lang: "ja",
    target_lang: "zh",
    status: "translating",
    chapter_count: 5,
    total_word_count: 40,
    done_chapters: 2,
  },
  {
    ...project,
    id: "book-3",
    name: projectNames["book-3"],
    title: "Short story sample",
    fmt: "text",
    source_lang: "en",
    target_lang: "zh",
    status: "done",
    chapter_count: 1,
    total_word_count: 8,
    done_chapters: 1,
  },
];
export const chapter = {
  index: 0,
  title: "Chapter One",
  title_translated: null,
  status: "done",
  word_count: 3,
  target_word_count: 3,
} satisfies Output<"ChapterSummary">;
const chapters = [
  { ...chapter, title_translated: "Chapter One: Departure" },
  {
    index: 1,
    title: "Chapter Two",
    title_translated: "Chapter Two: The Road",
    status: "done",
    word_count: 2,
    target_word_count: 2,
  },
  {
    index: 2,
    title: "Chapter Three",
    title_translated: "Chapter Three: Arrival",
    status: "done",
    word_count: 2,
    target_word_count: 2,
  },
] satisfies Output<"ChapterSummary">[];

type Segment = Output<"SegmentOut">;
const segment = (index: number, source: string, target: string | null): Segment => ({
  index,
  source,
  target,
  target_before_polish: null,
  anchor: null,
  kind: "text",
});
/** Saved chapter text; the reader endpoints (`window`, `updates`, `issues`) derive from it. */
export const chapterTexts: Record<number, Output<"ChapterSegments">> = {
  0: {
    index: 0,
    title: "Chapter One",
    title_translated: "Chapter One: Departure",
    segments: [
      segment(0, "原文第一段", "Original translation"),
      segment(1, "原文第二段", "Second paragraph"),
      segment(2, "原文第三段", "Third paragraph"),
    ],
    review_issues: [],
  },
  1: {
    index: 1,
    title: "Chapter Two",
    title_translated: "Chapter Two: The Road",
    segments: [segment(0, "道の始まり", "The road begins"), segment(1, "影が伸びる", "Shadows grow long")],
    review_issues: [],
  },
  2: {
    index: 2,
    title: "Chapter Three",
    title_translated: "Chapter Three: Arrival",
    segments: [segment(0, "鐘楼に着く", "Reaching the bell tower"), segment(1, "鐘が鳴る", "The bell rings")],
    review_issues: [],
  },
};

export const workflow = {
  source: "snapshot",
  kind: "translation",
  status: "done",
  run_id: "run-a",
  review_id: null,
  stages: [
    // label mirrors id: the client translates a known stage id, so the fixture
    // does not pin the UI to the language it happens to be written in.
    { id: "book_understanding", label: "book_understanding", enabled: true },
    { id: "translation", label: "translation", enabled: true },
    { id: "polish", label: "polish", enabled: true },
    { id: "review", label: "review", enabled: true },
    { id: "review_autofix", label: "review_autofix", enabled: true },
    { id: "annotation_alignment", label: "annotation_alignment", enabled: false },
  ],
  progress: null,
  progress_quiet: false,
} satisfies Output<"WorkflowOut">;
const modelOperations = [
  { id: "translation.body", description: "Translate paragraphs" },
  { id: "review.verify", description: "Verify issues with evidence" },
  { id: "autofix.verify", description: "Verify issues before publication" },
];
export const effective = {
  language: { source: "ja", target: "en" },
  llm: {
    preset: "deepseek",
    providers: { deepseek: { kind: "deepseek" } },
    models: { "deepseek/deepseek-flash": {} },
    routes: Object.fromEntries(modelOperations.map(({ id }) => [id, { model: "deepseek/deepseek-flash" }])),
  },
  segment: { max_tokens_per_batch: 1800, max_tokens_per_segment: 1200 },
  pipeline: {
    book_understanding: true,
    polish: true,
    review: true,
    review_autofix: true,
    annotation_alignment: true,
    review_concurrency: 4,
    pdf_backend: "mineru",
  },
  output: { about_page: true },
};
export const projectEffective = {
  ...effective,
  llm: { routes: effective.llm.routes, budget: {} },
};
const registeredModels = {
  "deepseek/deepseek-flash": {
    provider: "deepseek", model: "deepseek-flash", thinking_levels: ["off", "low", "high", "max"],
    thinking_value: "high",
  },
};
export const configuration = {
  yaml: JSON.stringify(projectEffective, null, 2),
  effective: projectEffective,
  registered_models: registeredModels,
  routes: [{ operation: "translation.body", profile: "deepseek/deepseek-flash", provider: "deepseek", model: "deepseek-flash" }],
  editable: true,
} satisfies Output<"ProjectConfigOut">;
export const globalConfiguration = {
  yaml: JSON.stringify(effective, null, 2),
  effective,
  default_template: "标准翻译",
  revision: 0,
  registered_models: registeredModels,
} satisfies Output<"GlobalConfigOut">;
export const capabilities = {
  languages: [
    { code: "zh", name: "中文" },
    { code: "en", name: "英语" },
    { code: "ja", name: "日语" },
  ],
  input_formats: ["epub", "docx", "txt", "pdf"],
  output_formats: ["epub", "txt", "html", "markdown", "docx", "pdf"],
  pdf: {
    backends: ["mineru", "babeldoc"],
    export_backends: ["babeldoc"],
  },
  providers: ["deepseek"],
  default_models: { deepseek: "deepseek-flash", gemini: "gemini-3.6-flash" },
  operations: modelOperations.map(spec => ({
    workflows: ["translate"], flags: [], review: false, resumable_conversation: false,
    protocol_version: 1, ...spec,
  })),
} satisfies Output<"Capabilities">;
export const preview = {
  title: "Source preview",
  fmt: "epub",
  chapter_count: 3,
  total_word_count: 1200,
  source_lang: "ja",
  chapters: [
    { index: 0, title: "One", word_count: 400 },
    { index: 1, title: "Two", word_count: 400 },
    { index: 2, title: "Three", word_count: 400 },
  ],
} satisfies Output<"UploadPreview">;

/** Event log, oldest first; `listEvents` answers the newest `limit` entries of one type. */
export const events = [
  {
    id: 1, type: "run_initialized", created_at: "2026-10-05T09:00:00Z",
    payload: { title: "原文", fmt: "epub", source_lang: "ja", target_lang: "en", chapters: 3, config: {} },
  },
  {
    id: 2, type: "llm_routing_plan", created_at: "2026-10-05T09:00:01Z",
    payload: { routes: [{ operation: "translation.body", profile: "deepseek/deepseek-flash", model: "deepseek-flash" }] },
  },
  {
    id: 3, type: "llm_usage", created_at: "2026-10-05T09:01:00Z",
    payload: {
      profile: "deepseek/deepseek-flash", connection: "deepseek", provider: "deepseek", model: "deepseek-flash",
      operation: "translation.body", prompt_tokens: 70, completion_tokens: 30, total_tokens: 100,
    },
  },
  {
    id: 4, type: "chapter_done", created_at: "2026-10-05T09:02:00Z",
    payload: { chapter: 0, title: "Chapter One" },
  },
  {
    id: 5, type: "pipeline_error", created_at: "2026-10-05T09:03:00Z",
    payload: {
      error: "Model connection refused",
      traceback: "Traceback (most recent call last):\n  File \"secret_module.py\", line 1",
    },
  },
] satisfies Output<"EventOut">[];

export const reviewRun = {
  id: "review-1",
  review_id: "review-1",
  status: "completed",
  created_at: "2026-10-05T10:00:00Z",
  issues: [],
  changes: [],
  autofix: {},
  summary: {},
  result: {},
  items: [
    {
      id: "issue-1",
      kind: "issue",
      type: "terminology",
      detail: "Inconsistent rendering of the bell tower",
      suggestion: "Use “bell tower” throughout",
      status: "pending",
      location: {
        chapter: 0, text_index: 2, segment_index: 2, chapter_title: "Chapter One",
        source: "原文第三段", current_target: "Third paragraph",
      },
      evidence: [],
      issue: {},
      changes: [],
      publications: [],
    },
  ],
} satisfies Output<"ReviewRun">;

function tableData(): Record<string, unknown> {
  const table: Record<string, unknown> = {
    "/capabilities": capabilities,
    "/settings": globalConfiguration,
    "/desktop/external-credentials/mineru": {
      mode: "manual", storage: null, available: false, environment: "MINERU_API_KEY",
      system_storage_available: false, requires_key: true,
    } satisfies Required<desktopComponents["schemas"]["MinerUCredentialStatus"]>,
    "/strategies/templates": [
      {
        name: "标准翻译",
        description: "完整流程",
        time_factor: 1,
        recommended: true,
        steps: {},
      },
    ] satisfies Output<"StrategyTemplateOut">[],
    "/projects": [project, ...extraProjects],
    [`/projects/${pid}`]: project,
    [`/projects/${pid}/chapters`]: chapters,
    [`/projects/${pid}/config`]: configuration,
    [`/projects/${pid}/models`]: configuration.routes,
    [`/projects/${pid}/preview`]: preview,
    [`/projects/${pid}/glossary/terms`]: [],
    [`/projects/${pid}/glossary/conflicts`]: [],
    [`/projects/${pid}/review/runs`]: [],
    [`/projects/${pid}/events`]: events,
    [`/projects/${pid}/analysis`]: {
      analysis: {
        genre: "青年向奇幻冒险，轻小说质感",
        tone: "沉静克制，关键冲突处转为激昂",
        narration: "第三人称限知，紧贴主角视角",
        pacing: "前缓后急，每章末尾留钩子",
        register: "口语化书面语，避免文言与过度书面腔",
        dialogue_style: "短句为主，潜台词多，角色语气区分明显",
        rhetoric: "以意象化比喻为主，少用夸张排比",
        style_guide:
          "译文段落以 2–4 句为宜；保留原文的短段落节奏。称呼与专有名词全书统一：\n" +
          "· 「霧の谷」→ Mist Valley（首次出现加注原文）\n" +
          "· 角色台词使用口语缩写，叙述保持中性书面语\n" +
          "· 拟声词按目标语言习惯意译，不逐字照搬",
        book_synopsis:
          "少年遥真在祭典之夜觉醒了听见「地脉呼吸」的能力，被迫离开故乡雾谷，\n" +
          "循着断续的地脉声寻找传说中的沉眠钟楼。旅途中他与失忆的钟守结伴，\n" +
          "逐一平息因地脉紊乱而苏醒的旧物，也逐渐发现自己正是钟楼选中的「敲钟人」。",
      },
      chapter_digests: [
        { index: 0, title: "Chapter One", digest: "祭典之夜，遥真第一次听见地脉的低鸣。" },
        { index: 1, title: "Chapter Two", digest: "官道上的商队遭「倒行的影子」袭击。" },
        { index: 2, title: "Chapter Three", digest: "抵达沉眠钟楼，遥真以钟舌敲钟，地脉归位。" },
      ],
    } satisfies Output<"AnalysisOut">,
    [`/projects/${pid}/stats`]: {
      usage: {
        schema_version: 2,
        totals: { total_tokens: 100, prompt_tokens: 70, completion_tokens: 30, calls: 1 },
        by_model: { "deepseek-flash": { prompt_tokens: 70, completion_tokens: 30, total_tokens: 100, calls: 1 } },
        by_provider: { deepseek: { prompt_tokens: 70, completion_tokens: 30, total_tokens: 100, calls: 1 } },
        by_stage: { translation: { prompt_tokens: 70, completion_tokens: 30, total_tokens: 100, calls: 1 } },
        by_tier: { strong: { prompt_tokens: 70, completion_tokens: 30, total_tokens: 100, calls: 1 } },
        // Only proper names here: stage and tier labels are translated by the client from their id.
        labels: { "deepseek-flash": "Deepseek Flash", deepseek: "Deepseek" },
      },
      timing: {
        total_seconds: 12,
        runs: [
          { id: "run-3", operation: "review", status: "done", started_at: "2026-10-05T09:40:00Z", elapsed_seconds: 1.4 },
          { id: "run-2", operation: "polish", status: "done", started_at: "2026-10-05T09:20:00Z", elapsed_seconds: 3.2 },
          { id: "run-1", operation: "translation", status: "done", started_at: "2026-10-05T09:00:00Z", elapsed_seconds: 7.4 },
        ],
      },
      live: null,
    } satisfies Output<"ProjectStats">,
    [`/projects/${pid}/workflow`]: workflow,
    [`/projects/${pid}/exports`]: [],
  };
  for (const [ci, text] of Object.entries(chapterTexts)) table[`/projects/${pid}/review/${ci}`] = text;
  return table;
}

export interface FixtureResponse {
  status: number;
  json: unknown;
}

/**
 * Mutable fixture state: writes replace table entries by path (configuration, terms, chapters,
 * exports, the project list). The Vite sandbox also simulates translation runs.
 */
export interface SandboxState {
  runs: Record<string, { startedAt: number | null; pausedAt: number | null }>;
  /** Table entries replaced by writes, keyed by path; they win over the table and overrides. */
  writes: Record<string, unknown>;
  /** Number of list reads each in-flight export has seen; it completes on the second. */
  exportReads: Record<string, number>;
}
export function createSandboxState(): SandboxState {
  return { runs: {}, writes: {}, exportReads: {} };
}

export const RUN_MS = 15_000;

export function runRatio(run?: { startedAt: number | null; pausedAt: number | null }): number | null {
  if (!run?.startedAt) return null;
  return Math.min(1, ((run.pausedAt ?? Date.now()) - run.startedAt) / RUN_MS);
}

function projectView(
  project: Record<string, unknown>,
  ratio: number | null,
  paused: boolean,
): Record<string, unknown> {
  if (ratio === null) return project;
  if (ratio >= 1) return { ...project, status: "done" };
  return { ...project, status: paused ? "paused" : "translating" };
}

/** Overlay the simulated run (Vite sandbox only) on project, chapter and workflow reads. */
function evolveSandbox(json: unknown, path: string, state: SandboxState): unknown {
  if (path === "/projects" && Array.isArray(json)) {
    return json.map((entry) => {
      const project = entry as Record<string, unknown>;
      const run = state.runs[String(project.id)];
      return projectView(project, runRatio(run), !!run?.pausedAt);
    });
  }
  const match = path.match(/^\/projects\/([^/]+)(\/.*)?$/);
  if (!match || !json || typeof json !== "object") return json;
  const run = state.runs[match[1]];
  const ratio = runRatio(run);
  if (ratio === null) return json;
  const rest = match[2] || "";
  if (rest === "") return projectView(json as Record<string, unknown>, ratio, !!run?.pausedAt);
  if (rest === "/chapters" && Array.isArray(json)) {
    if (ratio >= 1) return json;
    const chapters = json as { word_count?: number }[];
    const total = chapters.reduce((sum, c) => sum + (c.word_count || 0), 0) || 1;
    let cumulative = 0;
    return chapters.map((entry) => {
      const start = cumulative;
      const span = entry.word_count || 0;
      cumulative += span;
      const local = Math.min(1, Math.max(0, (ratio * total - start) / (span || 1)));
      const target = Math.round(span * local);
      return {
        ...(entry as object),
        target_word_count: target,
        status: target >= span ? "done" : target > 0 ? "translating" : "pending",
      };
    });
  }
  if (rest === "/workflow") {
    const workflow = json as Record<string, unknown>;
    const stages = Array.isArray(workflow.stages) ? (workflow.stages as { enabled?: boolean }[]) : [];
    const enabled = stages.filter((stage) => stage.enabled !== false).length || 1;
    if (ratio >= 1) return { ...workflow, status: "done", progress: null };
    if (run?.pausedAt) return { ...workflow, status: "paused" };
    return {
      ...workflow,
      status: "running",
      progress: {
        label: "translation",
        done: Math.min(enabled, Math.floor(ratio * (enabled + 1))),
        total: enabled,
        updated_at: new Date().toISOString(),
      },
    };
  }
  return json;
}

/** Any other project id reuses the book-1 fixture family, with the listed project's identity. */
function swapProjectId(value: unknown, listed: Record<string, unknown>): unknown {
  if (Array.isArray(value)) return value.map((item) => swapProjectId(item, listed));
  if (value && typeof value === "object") {
    const record = value as Record<string, unknown>;
    if (record.id === pid) return { ...record, ...listed };
    if (record.project_id === pid) return { ...record, project_id: listed.id };
  }
  return value;
}

function read(data: Record<string, unknown>, path: string): unknown {
  if (path in data) return data[path];
  const match = path.match(/^\/projects\/([^/]+)(\/.*)?$/);
  if (!match || match[1] === pid) return undefined;
  const template = `/projects/${pid}${match[2] ?? ""}`;
  if (!(template in data)) return undefined;
  const list = (data["/projects"] as Record<string, unknown>[] | undefined) ?? [];
  const listed = list.find((entry) => entry.id === match[1]) ??
    extraProjects.find((entry) => entry.id === match[1]) ?? { id: match[1], name: projectNames[match[1]] ?? match[1] };
  return swapProjectId(data[template], listed);
}

const ok = (json: unknown): FixtureResponse => ({ status: 200, json });
const failure = (status: number, code: string, message: string): FixtureResponse => ({
  status,
  json: { code, message, detail: message },
});
const parse = (rawBody?: string): Record<string, unknown> => {
  try {
    const value: unknown = JSON.parse(rawBody || "{}");
    return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
  } catch {
    return {};
  }
};

/** Writes that change what later reads return. Null when the request is not one of them. */
function mutate(
  verb: string,
  path: string,
  rawBody: string | undefined,
  data: Record<string, unknown>,
  writes: Record<string, unknown>,
  exportReads: Record<string, number>,
): FixtureResponse | null {
  const body = () => parse(rawBody);
  if (verb === "PUT" && (path === "/settings" || /^\/projects\/[^/]+\/config$/.test(path))) {
    const base = read(data, path) as typeof configuration | typeof globalConfiguration | undefined;
    if (!base) return null;
    const { yaml, revision } = body() as { yaml?: string; revision?: number };
    if ("revision" in base && typeof revision === "number" && revision !== base.revision)
      return failure(409, "settings_conflict", "Settings changed since they were read.");
    let effective: unknown;
    try {
      effective = JSON.parse(yaml ?? "");
    } catch {
      return failure(422, "invalid_configuration", "The mock API accepts JSON configuration only.");
    }
    const value = { ...base, yaml, effective, ...("revision" in base ? { revision: base.revision + 1 } : {}) };
    writes[path] = value;
    return ok(value);
  }
  const project = path.match(/^\/projects\/([^/]+)$/);
  if (verb === "DELETE" && project) {
    const list = (read(data, "/projects") as { id: string }[] | undefined) ?? [];
    writes["/projects"] = list.filter((entry) => entry.id !== project[1]);
    return ok({ message: "deleted" });
  }
  const terms = path.match(/^(\/projects\/[^/]+\/glossary\/terms)(?:\/([^/]+))?$/);
  if (terms && terms[2] !== "lookup") {
    const list = [...((read(data, terms[1]) as Output<"TermOut">[] | undefined) ?? [])];
    const source = terms[2] === undefined ? undefined : decodeURIComponent(terms[2]);
    const term = (value: Record<string, unknown>): Output<"TermOut"> => ({
      reading: "", type: "term", gender: "", aliases: [], first_chapter: null, note: "", status: "ok",
      ...(value as Partial<Output<"TermOut">>), source: String(value.source ?? ""), target: String(value.target ?? ""),
    });
    if (verb === "POST" && source === undefined) {
      const added = term(body());
      if (list.some((entry) => entry.source === added.source))
        return failure(409, "term_exists", `The term ${added.source} already exists.`);
      writes[terms[1]] = [...list, added];
      return ok(added);
    }
    if (source === undefined) return null;
    const at = list.findIndex((entry) => entry.source === source);
    if (at < 0) return failure(404, "term_not_found", `No term ${source}.`);
    if (verb === "PUT") {
      list[at] = term({ ...list[at], ...body(), source: body().source ?? source });
      writes[terms[1]] = list;
      return ok(list[at]);
    }
    if (verb === "DELETE") {
      writes[terms[1]] = list.filter((entry) => entry.source !== source);
      return ok({ message: "deleted" });
    }
  }
  const imported = path.match(/^(\/projects\/[^/]+\/glossary)\/import$/);
  if (verb === "POST" && imported) {
    // Imported rows may omit the fields a stored term always carries.
    const incoming = ((body().terms as Partial<Output<"TermOut">>[] | undefined) ?? []);
    const key = `${imported[1]}/terms`;
    const list = [...((read(data, key) as Output<"TermOut">[] | undefined) ?? [])];
    let conflicts = 0;
    for (const item of incoming) {
      const at = list.findIndex((entry) => entry.source === item.source);
      const value = { first_chapter: null, status: "ok", ...item } as Output<"TermOut">;
      if (at < 0) list.push(value);
      else {
        conflicts += list[at].target !== item.target ? 1 : 0;
        list[at] = value;
      }
    }
    writes[key] = list;
    return ok({ imported: incoming.length, conflicts });
  }
  const resolved = path.match(/^(\/projects\/[^/]+\/glossary\/conflicts)\/(\d+)\/resolve$/);
  if (verb === "POST" && resolved) {
    const list = (read(data, resolved[1]) as { id: number }[] | undefined) ?? [];
    writes[resolved[1]] = list.filter((entry) => entry.id !== Number(resolved[2]));
    return ok({ message: "resolved" });
  }
  const edit = path.match(/^(\/projects\/[^/]+)\/review\/(\d+)\/segments\/(\d+)$/);
  if (verb === "PUT" && edit) {
    const key = `${edit[1]}/review/${edit[2]}`;
    const chapter = read(data, key) as Output<"ChapterSegments"> | undefined;
    const at = chapter?.segments.findIndex((s) => s.index === Number(edit[3])) ?? -1;
    if (!chapter || at < 0) return failure(404, "segment_not_found", "Paragraph not found");
    const { target, expected_target } = body() as { target: string; expected_target?: string | null };
    if (expected_target !== undefined && expected_target !== chapter.segments[at].target)
      return { status: 409, json: { detail: "This paragraph changed; reload its latest translation before saving" } };
    const segments = [...chapter.segments];
    segments[at] = { ...segments[at], target };
    writes[key] = { ...chapter, segments };
    return ok({ ok: true });
  }
  const analysis = path.match(/^(\/projects\/[^/]+)\/(?:analysis|chapter-digests\/(\d+))$/);
  if (verb === "PUT" && analysis) {
    const key = `${analysis[1]}/analysis`;
    const saved = read(data, key) as { chapter_digests: { index: number }[] } | undefined;
    if (!saved) return null;
    writes[key] = analysis[2] === undefined
      ? { ...saved, ...body() }
      : {
        ...saved,
        chapter_digests: saved.chapter_digests.map((entry) => (entry.index === Number(analysis[2]) ? { ...entry, ...body() } : entry)),
      };
    return ok({ ok: true });
  }
  const title = path.match(/^(\/projects\/[^/]+)\/chapters\/(\d+)\/title$/);
  if (verb === "PUT" && title) {
    const { title_translated } = body() as { title_translated: string };
    const key = `${title[1]}/review/${title[2]}`;
    const chapter = read(data, key) as Output<"ChapterSegments"> | undefined;
    if (chapter) writes[key] = { ...chapter, title_translated };
    const listKey = `${title[1]}/chapters`;
    const list = (read(data, listKey) as Output<"ChapterSummary">[] | undefined) ?? [];
    writes[listKey] = list.map((row) => (row.index === Number(title[2]) ? { ...row, title_translated } : row));
    return ok({ index: Number(title[2]), title_translated });
  }
  const exportsPath = path.match(/^(\/projects\/([^/]+)\/exports)$/);
  if (verb === "POST" && exportsPath) {
    const list = (read(data, exportsPath[1]) as Output<"ExportOut">[] | undefined) ?? [];
    const options = body();
    const id = Math.max(0, ...list.map((record) => record.id)) + 1;
    const format = String(options.format || "epub");
    const record = {
      id, project_id: exportsPath[2], format, status: "queued", options, error: null,
      path: null, size: null, created_at: new Date().toISOString(),
    } satisfies Output<"ExportOut">;
    writes[exportsPath[1]] = [record, ...list];
    exportReads[`${exportsPath[1]}/${id}`] = 0;
    return ok({ job_id: `export-${id}`, project_id: exportsPath[2], kind: "assemble", export_id: id });
  }
  return null;
}

/** Each list read moves a queued export forward: queued → running → done. */
function advanceExports(path: string, json: unknown, writes: Record<string, unknown>, reads: Record<string, number>) {
  if (!/^\/projects\/[^/]+\/exports$/.test(path) || !Array.isArray(json)) return json;
  const next = (json as Output<"ExportOut">[]).map((record) => {
    const key = `${path}/${record.id}`;
    if (!(key in reads) || record.status === "done" || record.status === "failed") return record;
    reads[key] += 1;
    if (reads[key] < 2) return { ...record, status: "running" };
    return {
      ...record, status: "done", size: 2048,
      path: `/exports/${record.project_id}-${record.id}.${record.format === "markdown" ? "md" : record.format}`,
    };
  });
  writes[path] = next;
  return next;
}

function eventsFixture(list: Output<"EventOut">[], rawPath: string): Output<"EventOut">[] {
  const params = new URL(rawPath, "http://fixture").searchParams;
  const type = params.get("type");
  const limit = Number(params.get("limit") || 200);
  const typed = type ? list.filter((event) => event.type === type) : list;
  return typed.slice(Math.max(0, typed.length - limit));
}

function precisionDraftsFixture(ci: number, si: number): Output<"PrecisionDraftsOut"> {
  return {
    chapter_index: ci, segment_index: si, available: false, reason: "no_archive",
    candidates: [], synthesized_target: null, before_polish_candidate: null,
  };
}

/**
 * Method-aware fixture resolution shared by `fakeApi`, the Vite `MOCK_API` middleware and the
 * in-page mock platform:
 *
 * - Writes that the pages re-read (configuration, settings with its `revision`, terms, imports,
 *   conflicts, paragraph edits with `expected_target`, chapter titles, exports, deletes) update
 *   `sandbox.writes`.
 * - GET/HEAD: writes, then per-test overrides, then the table, then 404 so unmocked reads show.
 * - Other writes: a per-test override of that path answers as given, else a generic success (or
 *   404 with `unknownWrite`). Tests that need a failing write register their own `page.route`.
 */
export function resolveFixture(
  method: string,
  rawPath: string,
  rawBody?: string,
  overrides: Record<string, unknown> = {},
  sandbox?: SandboxState,
  options?: { unknownWrite?: "ok" | "notFound"; simulateRuns?: boolean },
): FixtureResponse {
  const path = rawPath.replace(/^\/api/, "").split("?")[0];
  const verb = method.toUpperCase();
  const state = sandbox ?? createSandboxState();
  const simulateRuns = options?.simulateRuns ?? Boolean(sandbox);
  if (simulateRuns && verb === "POST") {
    const projectAction = path.match(/^\/projects\/([^/]+)\/(translate|resume|pause)$/);
    if (projectAction) {
      const [, id, kind] = projectAction;
      const run = (state.runs[id] ??= { startedAt: null, pausedAt: null });
      const ratio = runRatio(run);
      if (kind === "translate" && (!run.startedAt || (ratio !== null && ratio >= 1))) {
        run.startedAt = Date.now();
        run.pausedAt = null;
      }
      if (kind === "pause" && run.startedAt && !run.pausedAt) run.pausedAt = Date.now();
      if (kind === "resume" && run.startedAt && run.pausedAt) {
        run.startedAt += Date.now() - run.pausedAt;
        run.pausedAt = null;
      }
    }
  }
  const data = { ...tableData(), ...overrides, ...state.writes };
  const reader = path.match(/^(\/projects\/[^/]+)\/chapters\/(\d+)\/(window|updates|issues)$/);
  if (reader) {
    const chapter = read(data, `${reader[1]}/review/${reader[2]}`);
    if (chapter) return chapterReaderFixture(chapter, rawPath, rawBody);
    return failure(404, "chapter_not_found", "Chapter not found");
  }
  if (verb !== "GET" && verb !== "HEAD") {
    const written = mutate(verb, path, rawBody, data, state.writes, state.exportReads);
    if (written) return written;
  }
  if (verb === "GET" || verb === "HEAD") {
    const respond = (json: unknown): FixtureResponse =>
      ok(simulateRuns ? evolveSandbox(json, path, state) : json);
    const drafts = path.match(/^\/projects\/[^/]+\/chapters\/(\d+)\/segments\/(\d+)\/precision-drafts$/);
    if (drafts && !(path in data)) return respond(precisionDraftsFixture(Number(drafts[1]), Number(drafts[2])));
    const history = path.match(/^\/projects\/[^/]+\/review\/\d+\/segments\/\d+\/history$/);
    if (history && !(path in data)) return respond([]);
    if (/\/glossary\/terms\/page$/.test(path)) {
      const terms = (read(data, path.replace(/\/page$/, "")) as Record<string, unknown>[] | undefined) ?? [];
      return respond(termPageFixture(terms, rawPath));
    }
    if (/^\/projects\/[^/]+\/events$/.test(path))
      return respond(eventsFixture((read(data, path) as Output<"EventOut">[] | undefined) ?? [], rawPath));
    const run = path.match(/^(\/projects\/[^/]+\/review\/runs)\/([^/]+)$/);
    if (run && !(path in data)) {
      const runs = (read(data, run[1]) as { id: string }[] | undefined) ?? [];
      const found = runs.find((entry) => entry.id === decodeURIComponent(run[2]));
      return found ? respond(found) : failure(404, "review_not_found", "Review run not found");
    }
    const download = path.match(/^\/projects\/[^/]+\/(?:exports\/\d+\/download|glossary\/export)$/);
    if (download && !(path in data)) return respond({ downloaded: path });
    const value = read(data, path);
    if (value === undefined) return { status: 404, json: { detail: `Unexpected endpoint ${path}` } };
    return respond(advanceExports(path, value, state.writes, state.exportReads));
  }
  if (path in overrides) return ok(overrides[path]);
  if (verb === "POST" && path === "/settings/models/ping/draft") {
    const { draft_id: connection, models, provider } = parse(rawBody) as {
      draft_id?: string; models?: Record<string, unknown>; provider?: { kind?: string; base_url?: string };
    };
    return ok(Object.keys(models ?? {}).map(model => ({
      profile: `${connection}/${model}`, connection, model, provider: provider?.kind,
      endpoint: provider?.base_url ?? null, operations: [], ok: true, category: "ok",
      message: "Mock connection passed.", status_code: null, latency_ms: 42,
    })));
  }
  if (verb === "POST" && path === "/settings/models/list")
    return ok({ ok: true, models: ["deepseek-flash", "deepseek-pro"], category: "ok", message: "", status_code: null });
  if (verb === "POST" && /^\/projects\/[^/]+\/models\/check$/.test(path))
    return ok({ valid: true, operations: modelOperations.map(({ id }) => id) });
  if (verb === "POST" && path.endsWith("/glossary/terms/lookup")) {
    const sources = new Set((parse(rawBody) as { sources?: string[] }).sources);
    const terms = (read(data, path.replace(/\/lookup$/, "")) as { source: string }[] | undefined) ?? [];
    return ok(terms.filter((term) => sources.has(term.source)));
  }
  if (verb === "POST" && path === "/projects") {
    // Create accepts multipart form data; echo the requested name when present.
    const name = rawBody?.match(/"name"\s*:\s*"([^"]*)"/)?.[1] ?? project.name;
    const list = (read(data, "/projects") as { id: string }[] | undefined) ?? [];
    const created = { ...project, id: `book-new-${list.length + 1}`, name, status: "ready", done_chapters: 0 };
    state.writes["/projects"] = [...list, created];
    return ok(created);
  }
  const job = path.match(/^\/projects\/([^/]+)\/(translate|resume|review\/run)$/);
  if (verb === "POST" && job) return ok({ job_id: "mock-job", project_id: job[1], kind: job[2] });
  const project_id = path.match(/^\/projects\/([^/]+)/)?.[1];
  if (options?.unknownWrite === "notFound")
    return { status: 404, json: { detail: `Unexpected endpoint ${path}` } };
  return ok({ ok: true, message: "mock", job_id: "mock-job", task_id: "mock-job", project_id });
}

export function termPageFixture(terms: Record<string, unknown>[], rawPath: string) {
  const params = new URL(rawPath, "http://fixture").searchParams;
  const q = (params.get("q") || "").trim().toLowerCase();
  const filtered = terms.filter((term) =>
    (!params.get("type") || term.type === params.get("type")) &&
    (!q || [term.source, term.target, term.reading, term.note, ...((term.aliases || []) as string[])]
      .some((value) => String(value || "").toLowerCase().includes(q))),
  ).sort((a, b) => {
    const left = Array.from(String(a.source), (char) => char.codePointAt(0)!);
    const right = Array.from(String(b.source), (char) => char.codePointAt(0)!);
    for (let i = 0; i < Math.min(left.length, right.length); i++)
      if (left[i] !== right[i]) return left[i] - right[i];
    return left.length - right.length;
  });
  const offset = Number(params.get("offset") || 0);
  const limit = Number(params.get("limit") || 100);
  return { items: filtered.slice(offset, offset + limit), total: filtered.length };
}

export interface FakeApi {
  /** Writes made through this page, keyed by path (see `SandboxState.writes`). */
  state: SandboxState;
  /** Every API request the page sent, in order. */
  requests: { method: string; path: string; body?: string }[];
}

/**
 * Answer every API request of `page` from the fixtures. Register more specific `page.route`
 * handlers after this call: Playwright tries the newest route first.
 */
export async function fakeApi(
  page: Page,
  overrides: Record<string, unknown> = {},
  apiOrigin?: string,
): Promise<FakeApi> {
  const state = createSandboxState();
  const requests: FakeApi["requests"] = [];
  await page.routeWebSocket("**/ws/**", () => {});
  await page.route(apiOrigin ? `${apiOrigin}/**` : url => url.pathname.startsWith("/api/"), async (route) => {
    const url = new URL(route.request().url());
    const prefix = apiOrigin ? new URL(apiOrigin).pathname.replace(/\/$/, "") : "/api";
    const pathname = url.pathname.slice(prefix.length) + url.search;
    const method = route.request().method();
    const rawBody = method === "GET" ? undefined : route.request().postData() ?? undefined;
    requests.push({ method, path: pathname, body: rawBody });
    const { status, json } = resolveFixture(method, pathname, rawBody, overrides, state, { simulateRuns: false });
    return route.fulfill({ status, json });
  });
  return { state, requests };
}

type ReaderFixture = {
  index: number;
  title?: string;
  title_translated?: string | null;
  segments: {
    index: number; source: string; target?: string | null; target_before_polish?: string | null;
    kind?: string; anchor?: string | null;
  }[];
  review_issues?: unknown[];
};

function fixtureRevision(segment: ReaderFixture["segments"][number]) {
  let hash = 2166136261;
  for (const char of JSON.stringify([segment.index, segment.target ?? null, segment.target_before_polish ?? null]))
    hash = Math.imul(hash ^ char.charCodeAt(0), 16777619);
  return (hash >>> 0).toString(16).padStart(8, "0");
}

/** Model the reader's bounded wire contract; never send the complete fixture to the page. */
export function chapterReaderFixture(value: unknown, rawPath: string, rawBody?: string): FixtureResponse {
  const chapter = value as ReaderFixture;
  const url = new URL(rawPath, "http://fixture");
  const rows = chapter.segments.filter((s) => s.source.trim());
  const projectRow = (s: ReaderFixture["segments"][number], position: number) => ({
    ...s, target: s.target ?? null, target_before_polish: s.target_before_polish ?? null,
    kind: s.kind || "text", anchor: s.anchor ?? null, position, revision: fixtureRevision(s),
  });
  if (url.pathname.endsWith("/issues")) return { status: 200, json: chapter.review_issues || [] };
  if (url.pathname.endsWith("/updates")) {
    const known = new Map<number, string>(
      (parse(rawBody).segments as { index: number; revision: string }[] | undefined)?.map((s) => [s.index, s.revision]),
    );
    return { status: 200, json: rows.filter((s) => known.has(s.index)).map(projectRow)
      .filter((s) => known.get(s.index) !== s.revision)
      .map((s) => ({ index: s.index, target: s.target, target_before_polish: s.target_before_polish,
        revision: s.revision, previous_revision: known.get(s.index) })) };
  }
  const limit = Number(url.searchParams.get("limit") || 128);
  let offset = Number(url.searchParams.get("offset") || 0);
  let position: number | null = null;
  if (url.searchParams.has("around")) {
    position = rows.findIndex((s) => s.index === Number(url.searchParams.get("around")));
    if (position < 0) return { status: 404, json: { detail: "Paragraph not found" } };
    offset = Math.floor(position / limit) * limit;
  }
  return { status: 200, json: {
    index: chapter.index, title: chapter.title || "", title_translated: chapter.title_translated ?? null,
    total: rows.length, saved_count: rows.filter((s) => s.target != null).length,
    offset, position, segments: rows.slice(offset, offset + limit).map((s, i) => projectRow(s, offset + i)),
  } };
}

/** A chapter with `count` translated paragraphs, for windowed-loading checks. */
export function longChapter(index: number, count: number): Output<"ChapterSegments"> {
  return {
    index,
    title: `Long chapter ${index}`,
    title_translated: `Long chapter ${index} (translated)`,
    segments: Array.from({ length: count }, (_, i) => segment(i, `長い段落 ${i}`, `Long paragraph ${i}`)),
    review_issues: [],
  };
}
