import type { createTranslator, MessageKey } from "../i18n/catalog";
import type { Stats, TimingLedger, UsageCounters, UsageLedger } from "./types";

/** Pure usage-ledger and run-time helpers for the overview's accounting card. */

export type Translator = ReturnType<typeof createTranslator>;
export type UsageGroup = "by_stage" | "by_model" | "by_provider";

const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};

/** A non-negative finite number, else undefined. */
export function amount(value: unknown): number | undefined {
  return typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : undefined;
}

/** A counter that the ledger says no call reported stays unknown instead of zero. */
export function reportedAmount(slot: UsageCounters, field: string): number | undefined {
  const value = amount(slot[field]);
  const presence = amount(slot[field.replace(/_tokens$/, "_reported_calls")]);
  return presence === 0 && !value ? undefined : value;
}

/** Formats a duration in seconds in the interface language; unknown values read "—". */
export function formatDuration(value: unknown, t: Translator): string {
  const duration = amount(value);
  if (duration === undefined) return "—";
  if (duration < 60) return t("overview.durationSeconds", { seconds: Math.round(duration * 10) / 10 });
  const hours = Math.floor(duration / 3600);
  const minutes = Math.floor((duration % 3600) / 60);
  const seconds = Math.floor(duration % 60);
  return hours
    ? t("overview.durationHours", { hours, minutes, seconds })
    : t("overview.durationMinutes", { minutes, seconds });
}

/** Token parts as the ledger defines them: cached / written / uncached / unknown input, output and other. */
export function tokenParts(slot: UsageCounters) {
  const input = amount(slot.prompt_tokens) ?? 0;
  const output = amount(slot.completion_tokens) ?? 0;
  const total = amount(slot.total_tokens) ?? input + output;
  const legacy = slot.cache_unknown_tokens === undefined;
  let cached = reportedAmount(slot, "cache_hit_tokens");
  const miss = amount(slot.cache_miss_tokens) ?? 0;
  if (legacy && !cached && !amount(slot.cache_hit_reported_calls)) cached = undefined;
  const written = reportedAmount(slot, "cache_write_tokens");
  const uncached = reportedAmount(slot, "uncached_tokens");
  const reported = (cached ?? 0) + (written ?? 0) + (uncached ?? 0);
  // Historical misses cannot be split into cache writes and ordinary input.
  const validCache = reported <= input && (!legacy || (cached ?? 0) + miss <= input);
  return {
    input,
    output,
    other: Math.max(0, total - input - output),
    total,
    cachedInput: validCache ? cached : undefined,
    writtenInput: validCache ? written : undefined,
    uncachedInput: validCache ? uncached : undefined,
    unknownInput: validCache ? input - reported : input,
  };
}

/** Share of all input that was read from the cache, when the provider reported it. */
export function cacheRate(slot: UsageCounters): number | undefined {
  const parts = tokenParts(slot);
  const input = amount(slot.prompt_tokens);
  if (!input || parts.cachedInput === undefined) return undefined;
  return Math.max(0, Math.min(1, parts.cachedInput / input));
}

const SUMMED_FIELDS = [
  "calls",
  "prompt_tokens",
  "completion_tokens",
  "total_tokens",
  "cache_hit_tokens",
  "cache_miss_tokens",
  "cache_write_tokens",
  "uncached_tokens",
  "cache_unknown_tokens",
  "cache_write_5m_tokens",
  "cache_write_1h_tokens",
  "cache_hit_reported_calls",
  "cache_write_reported_calls",
  "uncached_reported_calls",
  "cache_write_5m_reported_calls",
  "cache_write_1h_reported_calls",
];

export type UsageRow = { id: string; label: string | null; slot: UsageCounters };

/**
 * Rows for one grouping, largest first. `label` is the ledger's own display label (null when it
 * has none; stage rows are then named by the caller in the interface language). A model's ledger
 * identity also includes inference options and output limits, so rows that share a model label
 * are combined in this presentation view.
 */
export function usageRows(usage: UsageLedger, group: UsageGroup): UsageRow[] {
  const labels = record(usage.labels);
  const rows = new Map<string, UsageRow>();
  for (const [id, value] of Object.entries(record(usage[group]))) {
    const label = typeof labels[id] === "string" ? (labels[id] as string).trim() : "";
    const key = group === "by_model" && label ? `model:${label}` : `id:${id}`;
    const original = record(value) as UsageCounters;
    const parts = tokenParts(original);
    const slot: UsageCounters = {
      ...original,
      cache_hit_tokens: parts.cachedInput,
      cache_write_tokens: parts.writtenInput,
      uncached_tokens: parts.uncachedInput,
      cache_unknown_tokens: parts.unknownInput,
    };
    const existing = rows.get(key);
    if (!existing) {
      rows.set(key, { id, label: label || null, slot: { ...slot } });
      continue;
    }
    for (const field of SUMMED_FIELDS) {
      const left = amount(existing.slot[field]);
      const right = amount(slot[field]);
      const partialCounter = field.startsWith("cache_") || field.startsWith("uncached_");
      existing.slot[field] =
        (left === undefined && right === undefined) || (!partialCounter && (left === undefined || right === undefined))
          ? undefined
          : (left ?? 0) + (right ?? 0);
    }
    delete existing.slot.cache_hit_rate;
  }
  return [...rows.values()].sort((a, b) => tokenParts(b.slot).total - tokenParts(a.slot).total || a.id.localeCompare(b.id));
}

const RUN_STATUSES: Record<string, MessageKey> = {
  running: "common.running",
  queued: "common.queued",
  completed: "common.completed",
  done: "common.completed",
  failed: "common.failed",
  error: "common.failed",
  interrupted: "common.interrupted",
  paused: "common.paused",
};

/** Label of a run or review status; unfamiliar codes stay visible as they are. */
export function runStatusLabel(status: string, t: Translator): string {
  return Object.hasOwn(RUN_STATUSES, status) ? t(RUN_STATUSES[status]) : status || "—";
}

/** Tone family of a run status for the run-time bars. */
export function runStatusTone(status: string): "failed" | "done" | "paused" | "running" | "idle" {
  if (status === "failed" || status === "error") return "failed";
  if (status === "completed" || status === "done") return "done";
  if (status === "interrupted" || status === "paused") return "paused";
  if (status === "running") return "running";
  return "idle";
}

export type RunRow = { id: string; operation: string; status: string; startedAt: string; seconds: number | undefined };

/** Recorded runs, newest first. */
export function timingRuns(timing: TimingLedger | undefined): RunRow[] {
  const runs = (timing as { runs?: unknown } | undefined)?.runs;
  if (!Array.isArray(runs)) return [];
  return runs
    .map(record)
    .filter((run) => typeof run.id === "string")
    .map((run) => ({
      id: String(run.id),
      operation: typeof run.operation === "string" ? run.operation : "",
      status: typeof run.status === "string" ? run.status : "",
      startedAt: typeof run.started_at === "string" ? run.started_at : "",
      seconds: amount(run.elapsed_seconds),
    }))
    .sort((a, b) => (Date.parse(b.startedAt) || 0) - (Date.parse(a.startedAt) || 0));
}

/**
 * Advance a live snapshot's running clocks by `elapsed` seconds. The backend says how long a
 * snapshot stays valid; the clock never runs further ahead than that before the next read.
 */
export function advanceTiming(stats: Stats | undefined, elapsed: number): TimingLedger | undefined {
  const timing = stats?.timing;
  const live = stats?.live;
  if (!timing || !live || !Array.isArray(timing.runs)) return timing;
  const step = Math.min(Math.max(0, Math.floor(elapsed)), amount(live.valid_for_seconds) ?? 0);
  if (!step) return timing;
  let increment = 0;
  const runs = timing.runs.map((run) => {
    if (run.status !== "running") return run;
    increment += step;
    return { ...run, elapsed_seconds: (amount(run.elapsed_seconds) ?? 0) + step };
  });
  return { ...timing, runs, total_seconds: (amount(timing.total_seconds) ?? 0) + increment };
}
