/**
 * Presentation helpers for the workbench: review runs and items, chapter review issues,
 * segment revision history and precision drafts. Labels are message keys resolved at render
 * time; everything here is pure so it can be unit-tested without the DOM.
 */
import { isMessageKey, type MessageKey } from "../i18n/catalog";
import { isApiFailure } from "../lib/error-codes";
import type { ChapterSummary, SegmentRevision } from "./types";

export type Tone = "neutral" | "info" | "success" | "warning" | "danger" | "accent";
type Translate = (key: MessageKey, values?: Record<string, unknown>) => string;

const ISSUE_TYPE: Record<string, MessageKey> = {
  missing: "review.typeOmission",
  omission: "review.typeOmission",
  added: "review.typeAddition",
  mistranslation: "review.typeMeaning",
  meaning: "review.typeMeaning",
  terminology: "review.typeTerm",
  term: "review.typeTerm",
  style: "review.typeStyle",
  pronoun: "review.typeReference",
  reference: "review.typeReference",
};

/** Readable issue type; an unfamiliar type stays visible as its raw identifier. */
export function issueTypeLabel(type: string | undefined, t: Translate): string {
  const key = type ? ISSUE_TYPE[type] : undefined;
  return key ? t(key) : type || t("review.typeOther");
}

const ITEM_STATUS: Record<string, { tone: Tone; key: MessageKey }> = {
  pending: { tone: "warning", key: "review.pending" },
  fixed: { tone: "success", key: "review.fixed" },
  failed: { tone: "danger", key: "review.failed" },
  unchanged: { tone: "neutral", key: "review.unchanged" },
};

export function itemStatus(status: string, t: Translate): { tone: Tone; label: string } {
  const meta = ITEM_STATUS[status];
  return meta ? { tone: meta.tone, label: t(meta.key) } : { tone: "neutral", label: status };
}

const ITEM_KIND: Record<string, MessageKey> = {
  issue: "review.typeOther",
  change: "review.itemChange",
  publication: "review.itemPublication",
};

export function itemKindLabel(kind: string, t: Translate): string {
  return ITEM_KIND[kind] ? t(ITEM_KIND[kind]) : kind;
}

const RUN_STATUS: Record<string, { tone: Tone; key: MessageKey }> = {
  completed: { tone: "success", key: "workbench.review.status.completed" },
  running: { tone: "info", key: "workbench.review.status.running" },
  failed: { tone: "danger", key: "workbench.review.status.failed" },
  error: { tone: "danger", key: "workbench.review.status.error" },
  paused: { tone: "warning", key: "workbench.review.status.paused" },
  interrupted: { tone: "warning", key: "workbench.review.status.interrupted" },
};

export function runStatus(status: string, t: Translate): { tone: Tone; label: string } {
  const meta = RUN_STATUS[status];
  return meta ? { tone: meta.tone, label: t(meta.key) } : { tone: "neutral", label: status };
}

/** Review summary counters; unknown fields keep their identifier as the label. */
export function summaryLabel(field: string, t: Translate): string {
  const key = `workbench.review.summary.${field}`;
  return isMessageKey(key) ? t(key) : field;
}

export function revisionLabel(kind: string, t: Translate): string {
  const key = `workbench.history.kind.${kind}`;
  return isMessageKey(key) ? t(key) : kind;
}

export const PRECISION_REASONS = ["no_archive", "incomplete", "source_mismatch", "ambiguous", "corrupt"] as const;

/** Why a paragraph has no precision drafts; an absent or unknown reason reads as "no archive". */
export function precisionReason(reason: string | null | undefined, t: Translate): string {
  const known = (PRECISION_REASONS as readonly string[]).includes(reason ?? "") ? reason : "no_archive";
  return t(`workbench.drafts.reason.${known}` as MessageKey);
}

export function formatDateTime(iso: string | null | undefined, locale?: string): string {
  if (!iso) return "—";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString(locale);
}

export function formatEventTime(iso: string | null | undefined, locale?: string): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(locale, { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

/** One revision as the drawer lists it; `comparison` marks the derived initial → current entry. */
export type HistoryEntry = SegmentRevision & { comparison?: boolean };

/**
 * Newest-first revisions plus, when no polish revision recorded both sides, a derived
 * "initial translation → current" comparison from the saved before-polish text. Older projects
 * keep only those two snapshots; the comparison is labelled so it is never mistaken for the
 * effect of polishing alone.
 */
export function historyEntries(
  entries: SegmentRevision[],
  beforePolish: string | null | undefined,
  current: string | null | undefined,
): HistoryEntry[] {
  const polished = entries.some((entry) => entry.kind === "polish" && entry.before !== null && entry.after !== null);
  if (beforePolish == null || current == null || polished || beforePolish === current) return entries;
  return [
    { id: "initial-current-comparison", kind: "snapshot", before: beforePolish, after: current, created_at: null, comparison: true },
    ...entries,
  ];
}

/** A review finding attached to one paragraph of the open chapter (`/chapters/{ci}/issues`). */
export type ChapterIssue = {
  /** Stable segment index the finding belongs to. */
  index: number;
  /** Reader position of that paragraph, used to load the window that holds it. */
  position: number | null;
  type: string;
  detail: string;
  suggestion: string;
  key: string | null;
};

const text = (value: unknown) => (typeof value === "string" ? value : "");
const integer = (value: unknown) => (typeof value === "number" && Number.isInteger(value) ? value : null);

export function parseChapterIssues(raw: readonly Record<string, unknown>[]): ChapterIssue[] {
  const issues: ChapterIssue[] = [];
  for (const entry of raw) {
    const index = integer(entry.index);
    if (index === null) continue;
    issues.push({
      index,
      position: integer(entry.text_position),
      type: text(entry.type),
      detail: text(entry.detail),
      suggestion: text(entry.suggestion),
      key: text(entry.issue_key) || null,
    });
  }
  return issues;
}

export function issuesBySegment(issues: readonly ChapterIssue[]): Map<number, ChapterIssue[]> {
  const bySegment = new Map<number, ChapterIssue[]>();
  for (const issue of issues) {
    const list = bySegment.get(issue.index);
    if (list) list.push(issue);
    else bySegment.set(issue.index, [issue]);
  }
  return bySegment;
}

/** Whole-book review needs every chapter translated (the backend refuses it otherwise). */
export function allChaptersTranslated(chapters: readonly ChapterSummary[]): boolean {
  return chapters.length > 0 && chapters.every((chapter) => chapter.status === "done");
}

/**
 * An optimistic-concurrency rejection: the saved value moved since it was read. A busy project
 * also answers 409, but with its own code and a different remedy.
 */
export function isStaleWrite(error: unknown): boolean {
  return isApiFailure(error) && error.status === 409 && error.code !== "project_busy";
}

/** Readable lines for the autofix block of a review run; empty when the run has no autofix. */
export function autofixLines(autofix: Record<string, unknown>, t: Translate): string[] {
  if (Object.keys(autofix).length === 0) return [];
  const value = (key: string) => {
    const raw = autofix[key];
    return typeof raw === "number" || typeof raw === "string" ? String(raw) : null;
  };
  const parts = [t("workbench.review.autofix.status", { status: value("status") ?? "—" })];
  const segments = value("applied_segment_count");
  const fixed = value("applied_issue_fix_count");
  const failed = value("failed_issue_count");
  if (segments !== null) parts.push(t("workbench.review.autofix.segments", { count: segments }));
  if (fixed !== null) parts.push(t("workbench.review.autofix.fixed", { count: fixed }));
  if (failed !== null) parts.push(t("workbench.review.autofix.failed", { count: failed }));
  const lines = [parts.join(" · ")];
  const changes = value("applied_change_count");
  if (changes !== null) lines.push(t("workbench.review.autofix.changes", { count: changes }));
  return lines;
}
