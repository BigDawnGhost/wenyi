/**
 * Data contracts used by the pages. Wire types come from the generated backend schema
 * (`@wenyi/shared-schema`); the few shapes the backend leaves open (usage ledgers, timing,
 * model routes) are narrowed here, and client-derived shapes (workflow phases, observed model
 * calls) are marked as such. Field names follow the HTTP API (snake_case).
 */
import type { components, paths } from "@wenyi/shared-schema";

type Schemas = components["schemas"];
/** FastAPI emits response defaults; request defaults remain optional. */
export type Output<Name extends keyof Schemas> = Required<Schemas[Name]>;

export type Project = Output<"Project">;
export type ProjectDetail = Output<"ProjectDetail">;
export type ProjectInput = Pick<Schemas["ProjectCreate"], "name"> & Partial<Schemas["ProjectCreate"]>;
export type UploadPreview = Output<"UploadPreview">;

export type ChapterSummary = Output<"ChapterSummary">;
export type ReaderSegment = Output<"ReaderSegment">;
export type ChapterWindow = Omit<Output<"ChapterWindow">, "segments"> & { segments: ReaderSegment[] };
export type ParagraphUpdate = Output<"ParagraphUpdate">;
export type SegmentOut = Output<"SegmentOut">;
export type ChapterSegments = Omit<Output<"ChapterSegments">, "segments"> & { segments: SegmentOut[] };

export type RevisionKind = Schemas["SegmentRevision"]["kind"];
/** Newest first. `before`/`after` null and empty string are distinct. */
export type SegmentRevision = Output<"SegmentRevision">;

export type PrecisionCandidate = Output<"PrecisionCandidateOut">;
export type PrecisionDrafts = Output<"PrecisionDraftsOut">;

export type ChapterTitleUpdate = Schemas["ChapterTitleUpdate"];
export type ChapterTitleOut = Output<"ChapterTitleOut">;

export type Term = Output<"TermOut">;
export type TermPage = Omit<Output<"TermPage">, "items"> & { items: Term[] };
export type Conflict = Output<"ConflictOut">;
export type ResolveConflict = { decision: "current" | "proposed" | "custom"; target?: string };
export type GlossaryExportFormat = NonNullable<
  NonNullable<paths["/projects/{pid}/glossary/export"]["get"]["parameters"]["query"]>["format"]
>;

/** The analysis document is open-ended; these are the fields the style page lays out. */
export type StyleAnalysis = {
  genre?: string;
  tone?: string;
  narration?: string;
  pacing?: string;
  register?: string;
  dialogue_style?: string;
  rhetoric?: string;
  style_guide?: string;
  book_synopsis?: string;
  characters?: { source: string; gender?: string; note?: string }[];
  [key: string]: unknown;
};

export type ChapterDigest = Output<"ChapterDigest">;
export type AnalysisPayload = { analysis: StyleAnalysis; chapter_digests: ChapterDigest[] };

export type ExportFormat = NonNullable<Schemas["ExportRequest"]["format"]>;
export type ExportRecord = Output<"ExportOut">;
export type ExportOptions = Partial<Schemas["ExportRequest"]>;
export type ExportEnqueued = Output<"AssembleEnqueued">;

/** `id` is the event sequence; `payload` holds the original flat event fields. */
export type EventOut = Output<"EventOut">;

export type JobEnqueued = Output<"JobEnqueued">;

export type PhaseId = "preparation" | "translation" | "review";
export type PhaseState = "pending" | "running" | "done" | "paused" | "failed" | "off";
export type WorkflowPhase = { id: PhaseId; state: PhaseState; done?: number; total?: number };
export type WorkflowStage = Output<"WorkflowStage">;
export type WorkflowOut = Output<"WorkflowOut">;

/** `/workflow` plus the three book phases the client derives from saved facts and live frames. */
export type Workflow = WorkflowOut & {
  phases: WorkflowPhase[];
  /** Readable failure from the live socket or the saved project row. */
  error?: string | null;
  /** Literal or translated label of the stage a live run reports. */
  stage?: string | null;
};

export type UsageCounters = {
  calls?: number;
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens?: number;
  cache_hit_tokens?: number;
  cache_miss_tokens?: number;
  cache_write_tokens?: number;
  uncached_tokens?: number;
  cache_unknown_tokens?: number;
  cache_write_5m_tokens?: number;
  cache_write_1h_tokens?: number;
  cache_hit_rate?: number;
  [key: string]: unknown;
};

/** Usage ledger (schema v3): totals plus per-tier/stage/model/provider buckets and labels. */
export type UsageLedger = {
  schema_version?: number;
  totals?: UsageCounters;
  by_tier?: Record<string, UsageCounters>;
  by_stage?: Record<string, UsageCounters>;
  by_model?: Record<string, UsageCounters>;
  by_provider?: Record<string, UsageCounters>;
  labels?: Record<string, string>;
  [key: string]: unknown;
};

export type TimingRun = {
  id: string;
  operation?: string;
  started_at?: string;
  finished_at?: string;
  elapsed_seconds?: number;
  status?: string;
};

export type TimingLedger = { total_seconds?: number; runs?: TimingRun[] };

export type LiveStats = Output<"LiveStatsMetadata">;
/** `/stats`; `timing` is absent until a run has been timed. */
export type Stats = { usage?: UsageLedger; timing?: TimingLedger; live?: LiveStats | null };

export type ReviewLocation = Schemas["ReviewLocation"];
export type ReviewItem = Schemas["ReviewItem"];
export type ReviewRun = Output<"ReviewRun">;

/** One resolved route of the routing plan; the backend leaves the shape open. */
export type ModelRoute = Record<string, unknown> & {
  operation?: string;
  profile?: string;
  provider?: string;
  provider_kind?: string;
  endpoint?: string | null;
  model?: string;
  max_output_tokens?: number | null;
  options?: Record<string, unknown>;
  origin?: string;
  fingerprint?: string;
  fallbacks?: string[];
};

export type RegisteredModel = Output<"RegisteredModel">;

export type ProjectConfig = Omit<Output<"ProjectConfigOut">, "routes"> & { routes: ModelRoute[] };
export type GlobalConfig = Output<"GlobalConfigOut">;
export type GlobalConfigInput = Schemas["GlobalConfigInput"];
export type ModelCheckResult = Output<"ModelCheckResult">;
export type ModelPingResult = Output<"ModelPingResult">;
export type DraftModelPingRequest =
  paths["/settings/models/ping/draft"]["post"]["requestBody"]["content"]["application/json"];
export type ModelListResult = Output<"ModelListResult">;
export type ModelListRequest =
  paths["/settings/models/list"]["post"]["requestBody"]["content"]["application/json"];
export type StrategyTemplate = Output<"StrategyTemplateOut">;

export type Capabilities = Output<"Capabilities">;

/** Model calls observed in the event log, grouped by profile/connection/provider/model. */
export type ObservedProfile = {
  profile: string;
  connection: string;
  provider: string;
  model: string;
  calls: number;
  operations: string[];
};

/** Run evidence read from the event log: the newest run snapshot, routing plan and model calls. */
export type ObservedConfig = {
  run_initialized: {
    at?: string | null;
    title?: string | null;
    fmt?: string | null;
    source_lang?: string | null;
    target_lang?: string | null;
    chapters?: number | null;
    config: Record<string, unknown>;
  } | null;
  routing_plan: { at?: string | null; routes: ModelRoute[] } | null;
  observed_profiles: ObservedProfile[];
  /** Number of usage events the profiles were counted from (the log endpoint is bounded). */
  usage_events: number;
};
