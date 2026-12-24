import { platform, type ProjectSource } from "../platform";
import type {
  AnalysisPayload,
  Capabilities,
  ChapterSegments,
  ChapterSummary,
  ChapterTitleOut,
  ChapterTitleUpdate,
  ChapterWindow,
  Conflict,
  DraftModelPingRequest,
  EventOut,
  ExportEnqueued,
  ExportOptions,
  ExportRecord,
  GlobalConfig,
  GlobalConfigInput,
  GlossaryExportFormat,
  JobEnqueued,
  ModelCheckResult,
  ModelListRequest,
  ModelListResult,
  ModelPingResult,
  ModelRoute,
  ObservedConfig,
  ObservedProfile,
  ParagraphUpdate,
  PrecisionDrafts,
  Project,
  ProjectConfig,
  ProjectDetail,
  ProjectInput,
  ReaderSegment,
  ResolveConflict,
  ReviewRun,
  SegmentRevision,
  Stats,
  StrategyTemplate,
  Term,
  TermPage,
  UploadPreview,
  WorkflowOut,
} from "../model/types";

const request = <T>(path: string, init?: RequestInit) => platform().request<T>(path, init);
const json = (method: string, body: unknown, signal?: AbortSignal): RequestInit => ({
  method,
  body: JSON.stringify(body),
  signal,
});
const enc = encodeURIComponent;

/** The event log endpoint returns at most this many of the newest events per type. */
export const EVENT_LIMIT = 1000;

function listEvents(pid: string, type?: string, limit = EVENT_LIMIT) {
  const query = new URLSearchParams({ limit: String(limit) });
  if (type) query.set("type", type);
  return request<EventOut[]>(`/projects/${pid}/events?${query}`);
}

/** Group usage events into model-call profiles, keeping the first-seen order. */
export function observedProfiles(events: EventOut[]): ObservedProfile[] {
  const profiles = new Map<string, ObservedProfile>();
  for (const event of events) {
    const payload = event.payload;
    const text = (key: string) => (typeof payload[key] === "string" ? (payload[key] as string) : "");
    const identity = [text("profile"), text("connection"), text("provider"), text("model")];
    const key = JSON.stringify(identity);
    let entry = profiles.get(key);
    if (!entry) {
      entry = {
        profile: identity[0],
        connection: identity[1],
        provider: identity[2],
        model: identity[3],
        calls: 0,
        operations: [],
      };
      profiles.set(key, entry);
    }
    entry.calls += 1;
    const operation = text("operation");
    if (operation && !entry.operations.includes(operation)) entry.operations.push(operation);
  }
  for (const entry of profiles.values()) entry.operations.sort();
  return [...profiles.values()];
}

function planRoutes(payload: Record<string, unknown>): ModelRoute[] {
  const routes = payload.routes;
  if (Array.isArray(routes)) return routes as ModelRoute[];
  if (!routes || typeof routes !== "object") return [];
  return Object.keys(routes)
    .sort()
    .map((key) => (routes as Record<string, ModelRoute>)[key]);
}

/** Run evidence for the overview and configuration pages, read from the event log. */
async function observedConfig(pid: string): Promise<ObservedConfig> {
  const [runs, plans, usage] = await Promise.all([
    listEvents(pid, "run_initialized", 1),
    listEvents(pid, "llm_routing_plan", 1),
    listEvents(pid, "llm_usage"),
  ]);
  const run = runs[runs.length - 1];
  const plan = plans[plans.length - 1];
  const field = (payload: Record<string, unknown>, key: string) => {
    const value = payload[key];
    return typeof value === "string" || typeof value === "number" ? value : null;
  };
  return {
    run_initialized: run
      ? {
          at: run.created_at ?? (field(run.payload, "ts") as string | null),
          title: field(run.payload, "title") as string | null,
          fmt: field(run.payload, "fmt") as string | null,
          source_lang: field(run.payload, "source_lang") as string | null,
          target_lang: field(run.payload, "target_lang") as string | null,
          chapters: field(run.payload, "chapters") as number | null,
          config: (run.payload.config as Record<string, unknown> | undefined) ?? {},
        }
      : null,
    routing_plan: plan ? { at: plan.created_at ?? null, routes: planRoutes(plan.payload) } : null,
    observed_profiles: observedProfiles(usage),
    usage_events: usage.length,
  };
}

/**
 * Every HTTP call the pages make. Transport, authorization and downloads come from the host's
 * platform services; this module only names paths and payloads.
 */
export const api = {
  // Projects.
  listProjects: () => request<Project[]>("/projects"),
  getProject: (pid: string) => request<ProjectDetail>(`/projects/${pid}`),
  createProject: (body: ProjectInput, file: ProjectSource) => {
    if ("upload" in file) return file.upload(body);
    const form = new FormData();
    form.append("project", JSON.stringify(body));
    form.append("file", file);
    return request<ProjectDetail>("/projects", { method: "POST", body: form });
  },
  deleteProject: (pid: string) => request<{ message: string }>(`/projects/${pid}`, { method: "DELETE" }),
  getPreview: (pid: string) => request<UploadPreview>(`/projects/${pid}/preview`),
  listChapters: (pid: string) => request<ChapterSummary[]>(`/projects/${pid}/chapters`),
  updateChapterTitle: (pid: string, ci: number, body: ChapterTitleUpdate) =>
    request<ChapterTitleOut>(`/projects/${pid}/chapters/${ci}/title`, json("PUT", body)),

  // Workflow.
  getWorkflow: (pid: string) => request<WorkflowOut>(`/projects/${pid}/workflow`),
  getStats: (pid: string) => request<Stats>(`/projects/${pid}/stats`),
  translate: (pid: string, strategy?: Record<string, unknown>) =>
    request<JobEnqueued>(`/projects/${pid}/translate`, json("POST", { strategy })),
  pause: (pid: string) => request<{ message: string }>(`/projects/${pid}/pause`, { method: "POST" }),
  resume: (pid: string) => request<JobEnqueued>(`/projects/${pid}/resume`, { method: "POST" }),
  listTemplates: () => request<StrategyTemplate[]>("/strategies/templates"),

  // Style analysis and chapter digests.
  getAnalysis: (pid: string) => request<AnalysisPayload>(`/projects/${pid}/analysis`),
  updateAnalysis: (pid: string, analysis: Record<string, unknown>) =>
    request<{ ok: boolean }>(`/projects/${pid}/analysis`, json("PUT", { analysis })),
  updateDigest: (pid: string, ci: number, digest: string) =>
    request<{ ok: boolean }>(`/projects/${pid}/chapter-digests/${ci}`, json("PUT", { digest })),

  // Glossary.
  listTermsPage: (
    pid: string,
    params: { q?: string; type?: string; offset: number; limit: number },
    signal?: AbortSignal,
  ) => {
    const query = new URLSearchParams();
    if (params.q) query.set("q", params.q);
    if (params.type) query.set("type", params.type);
    query.set("offset", String(params.offset));
    query.set("limit", String(params.limit));
    return request<TermPage>(`/projects/${pid}/glossary/terms/page?${query}`, { signal });
  },
  lookupTerms: (pid: string, sources: string[]) =>
    request<Term[]>(`/projects/${pid}/glossary/terms/lookup`, json("POST", { sources })),
  addTerm: (pid: string, body: Partial<Term>) =>
    request<Term>(`/projects/${pid}/glossary/terms`, json("POST", body)),
  updateTerm: (pid: string, source: string, body: Partial<Term>) =>
    request<Term>(`/projects/${pid}/glossary/terms/${enc(source)}`, json("PUT", body)),
  deleteTerm: (pid: string, source: string) =>
    request<{ message: string }>(`/projects/${pid}/glossary/terms/${enc(source)}`, { method: "DELETE" }),
  listConflicts: (pid: string) => request<Conflict[]>(`/projects/${pid}/glossary/conflicts`),
  resolveConflict: (pid: string, cid: number, body: ResolveConflict) =>
    request<{ message: string }>(`/projects/${pid}/glossary/conflicts/${cid}/resolve`, json("POST", body)),
  /** `body` is a complete JSON import document (see `glossaryImportBody`). */
  importGlossary: (pid: string, body: string) =>
    request<{ imported: number; conflicts?: number }>(`/projects/${pid}/glossary/import`, { method: "POST", body }),
  downloadGlossary: (pid: string, format: GlossaryExportFormat) =>
    platform().download(`/projects/${pid}/glossary/export?format=${format}`, `glossary.${format}`),

  // Exports.
  listExports: (pid: string) => request<ExportRecord[]>(`/projects/${pid}/exports`),
  createExport: (pid: string, body: ExportOptions) =>
    request<ExportEnqueued>(`/projects/${pid}/exports`, json("POST", body)),
  downloadExport: (pid: string, id: number) =>
    platform().download(`/projects/${pid}/exports/${id}/download`, "translation"),

  // Event log.
  listEvents,
  observedConfig,

  // Reader and proofreading.
  getChapter: (pid: string, ci: number, signal?: AbortSignal) =>
    request<ChapterSegments>(`/projects/${pid}/review/${ci}`, { signal }),
  chapterWindow: (
    pid: string,
    ci: number,
    offset: number,
    limit: number,
    around?: number,
    signal?: AbortSignal,
  ) => {
    const query = new URLSearchParams({ offset: String(offset), limit: String(limit) });
    if (around !== undefined) query.set("around", String(around));
    return request<ChapterWindow>(`/projects/${pid}/chapters/${ci}/window?${query}`, { signal });
  },
  /** Changed targets for paragraphs whose revision moved; never returns source text. */
  chapterUpdates: (
    pid: string,
    ci: number,
    segments: Pick<ReaderSegment, "index" | "revision">[],
    signal?: AbortSignal,
  ) => request<ParagraphUpdate[]>(`/projects/${pid}/chapters/${ci}/updates`, json("POST", { segments }, signal)),
  editSegment: (pid: string, ci: number, segIdx: number, target: string, expectedTarget: string | null) =>
    request<{ ok: boolean }>(
      `/projects/${pid}/review/${ci}/segments/${segIdx}`,
      json("PUT", { target, expected_target: expectedTarget }),
    ),
  segmentHistory: (pid: string, ci: number, segIdx: number) =>
    request<SegmentRevision[]>(`/projects/${pid}/review/${ci}/segments/${segIdx}/history`),
  precisionDrafts: (pid: string, ci: number, segIdx: number) =>
    request<PrecisionDrafts>(`/projects/${pid}/chapters/${ci}/segments/${segIdx}/precision-drafts`),
  chapterIssues: (pid: string, ci: number) =>
    request<Record<string, unknown>[]>(`/projects/${pid}/chapters/${ci}/issues`),

  // Whole-book review.
  listReviewRuns: (pid: string) => request<ReviewRun[]>(`/projects/${pid}/review/runs`),
  getReviewRun: (pid: string, rid: string) => request<ReviewRun>(`/projects/${pid}/review/runs/${enc(rid)}`),
  runAiReview: (pid: string) => request<JobEnqueued>(`/projects/${pid}/review/run`, json("POST", {})),

  // Project configuration.
  getConfig: (pid: string) => request<ProjectConfig>(`/projects/${pid}/config`),
  saveConfig: (pid: string, yaml: string) => request<ProjectConfig>(`/projects/${pid}/config`, json("PUT", { yaml })),
  modelRoutes: (pid: string) => request<ModelRoute[]>(`/projects/${pid}/models`),
  checkModels: (pid: string, workflow: "prepare" | "translate" | "review" = "translate") =>
    request<ModelCheckResult>(`/projects/${pid}/models/check`, json("POST", { workflow })),

  // Global settings.
  getGlobalConfig: () => request<GlobalConfig>("/settings"),
  saveGlobalConfig: (body: GlobalConfigInput) => request<GlobalConfig>("/settings", json("PUT", body)),
  pingDraftModels: (body: DraftModelPingRequest) =>
    request<ModelPingResult[]>("/settings/models/ping/draft", json("POST", body)),
  listRemoteModels: (body: ModelListRequest) =>
    request<ModelListResult>("/settings/models/list", json("POST", body)),
  capabilities: () => request<Capabilities>("/capabilities"),

  // Desktop project library (present only when the host offers the capability).
  importProject: (path: string) => request<ProjectDetail>("/desktop/projects/import", json("POST", { path })),
  admitProjectLocation: (path: string) =>
    request<{ path: string }>("/desktop/library/admit", json("POST", { path })).then((answer) => answer.path),
};

export type WenyiApi = typeof api;

/** Project statuses during which a run owns the project. */
export const ACTIVE_STATUSES = [
  "parsing",
  "queued",
  "preparing",
  "translating",
  "reviewing",
  "autofixing",
  "postprocessing",
  "pausing",
];
export const isProjectBusy = (status?: string | null) => ACTIVE_STATUSES.includes(status || "");
