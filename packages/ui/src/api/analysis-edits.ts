/**
 * Saving edits to the open-ended analysis document. The API has no revision field, so a save
 * first reads the latest document, applies only the fields this edit changed (every other key,
 * known or not, is kept as saved) and refuses when one of those fields changed elsewhere since
 * the edit began.
 */
import { api } from "./client";
import type { AnalysisPayload } from "../model/types";

export const fieldText = (value: unknown): string => (typeof value === "string" ? value : value == null ? "" : String(value));

export type AnalysisMerge = { analysis: Record<string, unknown>; changed: string[]; conflicts: string[] };

/** Apply `drafts` that differ from `base` on top of `latest`; report fields changed in both. */
export function mergeAnalysisEdits(
  latest: Record<string, unknown>,
  base: Record<string, string>,
  drafts: Record<string, string>,
): AnalysisMerge {
  const changed = Object.keys(drafts).filter((key) => drafts[key] !== (base[key] ?? ""));
  const conflicts = changed.filter((key) => {
    const saved = fieldText(latest[key]);
    return saved !== (base[key] ?? "") && saved !== drafts[key];
  });
  const analysis = { ...latest };
  for (const key of changed) analysis[key] = drafts[key];
  return { analysis, changed, conflicts };
}

/** Raised when the saved text moved since the edit began; carries the latest payload to show. */
export class AnalysisConflict extends Error {
  readonly latest: AnalysisPayload;
  constructor(latest: AnalysisPayload) {
    super("analysis_conflict");
    this.name = "AnalysisConflict";
    this.latest = latest;
  }
}

const queues = new Map<string, Promise<unknown>>();

/**
 * Run one project's analysis writes after another. Each reads the document, changes its own part
 * and writes the whole back, so two at once would drop the first one's change.
 */
function inTurn<T>(pid: string, write: () => Promise<T>): Promise<T> {
  const turn = (queues.get(pid) ?? Promise.resolve()).then(write);
  queues.set(pid, turn.catch(() => undefined));
  return turn;
}

/** Save changed analysis fields; resolves with the payload as it now stands on the server. */
export function saveAnalysisEdits(
  pid: string,
  base: Record<string, string>,
  drafts: Record<string, string>,
): Promise<AnalysisPayload> {
  return inTurn(pid, async () => {
    const latest = await api.getAnalysis(pid);
    const merge = mergeAnalysisEdits(latest.analysis, base, drafts);
    if (merge.conflicts.length) throw new AnalysisConflict(latest);
    if (merge.changed.length === 0) return latest;
    await api.updateAnalysis(pid, merge.analysis);
    return { ...latest, analysis: merge.analysis };
  });
}

/** Save one chapter digest with the same compare-before-write check. */
export function saveChapterDigest(pid: string, index: number, base: string, draft: string): Promise<AnalysisPayload> {
  return inTurn(pid, async () => {
    const latest = await api.getAnalysis(pid);
    const saved = latest.chapter_digests.find((entry) => entry.index === index)?.digest ?? "";
    if (saved !== base && saved !== draft) throw new AnalysisConflict(latest);
    if (draft !== saved) await api.updateDigest(pid, index, draft);
    return {
      ...latest,
      chapter_digests: latest.chapter_digests.map((entry) => (entry.index === index ? { ...entry, digest: draft } : entry)),
    };
  });
}
