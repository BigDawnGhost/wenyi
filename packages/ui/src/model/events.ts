import type { Locale, MessageKey } from "../i18n/catalog";
import { languageName, operationLabel, workflowStageLabel } from "../i18n/labels";
import type { EventOut } from "./types";
import { runStatusLabel, type Translator } from "./usage";

/** Event-log presentation: categories, badges and one readable line per event, in the interface language. */

export type EventCategory =
  | "prepare"
  | "request"
  | "usage"
  | "translation"
  | "review"
  | "glossary"
  | "title"
  | "export"
  | "failure";

/** Coarse categories for the event log chips, in display order. */
export const EVENT_CATEGORY_ORDER: readonly EventCategory[] = [
  "prepare",
  "request",
  "usage",
  "translation",
  "review",
  "glossary",
  "title",
  "export",
  "failure",
];

const CATEGORY_LABELS: Record<EventCategory, MessageKey> = {
  prepare: "eventLog.category.prepare",
  request: "eventLog.category.request",
  usage: "eventLog.category.usage",
  translation: "eventLog.category.translation",
  review: "eventLog.category.review",
  glossary: "eventLog.category.glossary",
  title: "eventLog.category.title",
  export: "eventLog.category.export",
  failure: "eventLog.category.failure",
};

export const categoryLabel = (category: EventCategory, t: Translator) => t(CATEGORY_LABELS[category]);

const CATEGORY_BY_TYPE: Record<string, EventCategory> = {
  pipeline_error: "failure",
  llm_request_failed: "failure",
  llm_request_scheduled: "request",
  llm_request_started: "request",
  llm_request_completed: "request",
  llm_retry_wait: "request",
  llm_usage: "usage",
  usage_summary: "usage",
  translate_run_started: "translation",
  translate_run_finished: "translation",
  batch_translated: "translation",
  batch_skipped: "translation",
  precision_batch_started: "translation",
  precision_stage: "translation",
  chapter_done: "translation",
  annotation_alignment_completed: "translation",
  manual_translation_edited: "translation",
  review_started: "review",
  review_finished: "review",
  review_autofix_finished: "review",
  chapter_reviewed: "review",
  batch_glossary_extracted: "glossary",
  chapter_glossary_extracted: "glossary",
  glossary_note_not_adopted: "glossary",
  glossary_history_alignment_deferred: "glossary",
  titles_translated: "title",
  chapter_title_edited: "title",
  assembled: "export",
  export_created: "export",
};

export function eventCategory(type: string): EventCategory {
  return CATEGORY_BY_TYPE[type] ?? "prepare";
}

export type EventTone = "info" | "success" | "warning" | "danger" | "neutral" | "accent";
export type EventBadge = { tone: EventTone; label: string };

const BADGES: Record<string, [EventTone, MessageKey]> = {
  run_initialized: ["neutral", "eventLog.category.prepare"],
  language_detected: ["neutral", "eventLog.category.prepare"],
  language_policy_resolved: ["neutral", "eventLog.category.prepare"],
  analysis_saved: ["neutral", "eventLog.category.prepare"],
  book_synopsis_saved: ["neutral", "eventLog.category.prepare"],
  book_understanding_chapter_digest_started: ["neutral", "eventLog.category.prepare"],
  book_understanding_chapter_digest_saved: ["neutral", "eventLog.category.prepare"],
  llm_request_scheduled: ["neutral", "eventLog.badge.request"],
  llm_request_started: ["info", "eventLog.badge.request"],
  llm_request_completed: ["success", "eventLog.badge.request"],
  llm_request_failed: ["danger", "eventLog.badge.requestFailed"],
  llm_retry_wait: ["warning", "eventLog.badge.retry"],
  llm_usage: ["neutral", "eventLog.category.usage"],
  llm_routing_plan: ["neutral", "eventLog.badge.routing"],
  usage_summary: ["neutral", "eventLog.badge.usageSummary"],
  translate_run_started: ["info", "eventLog.category.translation"],
  translate_run_finished: ["success", "eventLog.category.translation"],
  run_resumed: ["info", "eventLog.badge.run"],
  run_steps_started: ["info", "eventLog.badge.run"],
  run_steps_finished: ["success", "eventLog.badge.run"],
  task_paused: ["warning", "eventLog.badge.paused"],
  task_interrupted: ["warning", "eventLog.badge.interrupted"],
  task_completed: ["success", "eventLog.badge.completed"],
  pipeline_error: ["danger", "eventLog.badge.failed"],
  batch_translated: ["info", "eventLog.category.translation"],
  batch_skipped: ["neutral", "eventLog.category.translation"],
  batch_glossary_extracted: ["neutral", "eventLog.category.glossary"],
  chapter_glossary_extracted: ["neutral", "eventLog.category.glossary"],
  glossary_note_not_adopted: ["warning", "eventLog.category.glossary"],
  glossary_history_alignment_deferred: ["warning", "eventLog.category.glossary"],
  annotation_alignment_completed: ["neutral", "eventLog.badge.annotation"],
  titles_translated: ["info", "eventLog.category.title"],
  precision_batch_started: ["neutral", "eventLog.badge.precision"],
  precision_stage: ["neutral", "eventLog.badge.precision"],
  chapter_done: ["success", "eventLog.badge.completed"],
  chapter_reviewed: ["warning", "eventLog.category.review"],
  review_started: ["warning", "eventLog.category.review"],
  review_finished: ["success", "eventLog.category.review"],
  review_autofix_finished: ["warning", "eventLog.category.review"],
  assembled: ["success", "eventLog.category.export"],
  export_created: ["success", "eventLog.category.export"],
  manual_translation_edited: ["accent", "eventLog.badge.manualEdit"],
  chapter_title_edited: ["accent", "eventLog.category.title"],
};

export function badgeFor(type: string, t: Translator): EventBadge {
  const known = BADGES[type];
  // An unfamiliar event keeps its identifier visible rather than a guessed label.
  return known ? { tone: known[0], label: t(known[1]) } : { tone: "neutral", label: type.split("_")[0] || type };
}

const ERROR_CATEGORIES: Record<string, MessageKey> = {
  insufficient_balance: "eventLog.error.insufficientBalance",
  rate_limit: "eventLog.error.rateLimit",
  rate_limit_exceeded: "eventLog.error.rateLimit",
  authentication: "eventLog.error.authentication",
  invalid_request: "eventLog.error.invalidRequest",
  timeout: "eventLog.error.timeout",
  server_error: "eventLog.error.serverError",
  overloaded: "eventLog.error.overloaded",
  content_filter: "eventLog.error.contentFilter",
};
const RETRY_REASONS: Record<string, MessageKey> = {
  empty_response: "eventLog.retry.emptyResponse",
  invalid_json: "eventLog.retry.invalidJson",
  schema_error: "eventLog.retry.schemaError",
  timeout: "eventLog.error.timeout",
  rate_limit: "eventLog.error.rateLimit",
  server_error: "eventLog.error.serverError",
};
const BATCH_REASONS: Record<string, MessageKey> = { already_translated: "eventLog.batch.alreadyTranslated" };
const REJECTION_REASONS: Record<string, MessageKey> = {
  invalid_evidence_request: "eventLog.rejection.invalidEvidence",
  withdrawn: "eventLog.rejection.withdrawn",
};
const JOB_KINDS: Record<string, MessageKey> = {
  translation: "workflowPanel.bookTranslation",
  chapter_translation: "workflowPanel.bookTranslation",
  review: "common.wholeBookReview",
  prepare: "workflow.prepare",
  parse: "workflow.parse",
};

const text = (value: unknown): string => (value === null || value === undefined ? "" : String(value));
const num = (value: unknown): number => (typeof value === "number" && Number.isFinite(value) ? value : 0);
/** Zero-based chapter and paragraph indexes read one-based. */
const ordinal = (value: unknown): number => {
  const n = Number(value);
  return (Number.isFinite(n) ? n : 0) + 1;
};
const count = (value: unknown): number => (Array.isArray(value) ? value.length : 0);
const lookup = (table: Record<string, MessageKey>, value: unknown, t: Translator, fallback = text(value)) => {
  const key = table[text(value)];
  return key ? t(key) : fallback;
};
/** Only the first line of an error: stack traces stay in the server log. */
const firstLine = (value: unknown) => text(value).split(/\r?\n/, 1)[0].trim();

/** One-line summary for each event kind, derived only from its real payload. */
export function describeEvent(event: EventOut, t: Translator, locale: Locale): string {
  const p = event.payload;
  const op = (value: unknown) => (text(value) ? operationLabel(text(value), t) : "—");
  const kind = (value: unknown) => lookup(JOB_KINDS, value, t);
  switch (event.type) {
    case "run_initialized":
      return t("eventLog.describe.runInitialized", { chapters: text(p.chapters), title: text(p.title) });
    case "language_detected": {
      const code = text(p.source_lang);
      return t("eventLog.describe.languageDetected", { language: languageName(code, code, locale), code });
    }
    case "language_policy_resolved":
      return t("eventLog.describe.languagePolicy", {
        phase: workflowStageLabel(text(p.phase), text(p.phase), t),
        count: count(p.operations),
      });
    case "analysis_saved":
      return t("eventLog.describe.analysisSaved");
    case "book_synopsis_saved":
      return t("eventLog.describe.synopsisSaved", { count: text(p.synopsis).length });
    case "book_understanding_chapter_digest_started":
      return t("eventLog.describe.digestStarted", { count: count(p.chapters), workers: text(p.workers) });
    case "book_understanding_chapter_digest_saved":
      return t("eventLog.describe.digestSaved", { chapter: ordinal(p.chapter) });
    case "llm_request_scheduled":
      return t("eventLog.describe.requestScheduled", {
        operation: op(p.operation),
        profile: text(p.profile),
        attempt: text(p.attempt),
      });
    case "llm_request_started":
      return p.estimated_tokens !== undefined
        ? t("eventLog.describe.requestStartedEstimate", {
            operation: op(p.operation),
            profile: text(p.profile),
            tokens: p.estimated_tokens,
          })
        : t("eventLog.describe.requestStarted", { operation: op(p.operation), profile: text(p.profile) });
    case "llm_request_completed":
      return t("eventLog.describe.requestCompleted", { operation: op(p.operation), profile: text(p.profile) });
    case "llm_request_failed": {
      const reason = lookup(ERROR_CATEGORIES, p.error_category, t, text(p.error_category) || text(p.error_type));
      return p.status_code
        ? t("eventLog.describe.requestFailedStatus", { operation: op(p.operation), reason, status: text(p.status_code) })
        : t("eventLog.describe.requestFailed", { operation: op(p.operation), reason });
    }
    case "llm_retry_wait":
      return t("eventLog.describe.retryWait", {
        operation: op(p.operation),
        failed: text(p.failed_attempt),
        reason: lookup(RETRY_REASONS, p.reason, t, text(p.reason) || text(p.error_type)),
        seconds: text(p.wait_seconds),
        next: text(p.next_attempt),
      });
    case "llm_usage":
      return t("eventLog.describe.usage", {
        operation: op(p.operation),
        model: text(p.model),
        input: num(p.prompt_tokens),
        output: num(p.completion_tokens),
      });
    case "llm_routing_plan": {
      const routes = p.routes;
      const total = Array.isArray(routes) ? routes.length : routes && typeof routes === "object" ? Object.keys(routes).length : 0;
      return t("eventLog.describe.routingPlan", { count: total });
    }
    case "usage_summary": {
      const totals = (p.cumulative as { totals?: { calls?: unknown; total_tokens?: unknown } } | undefined)?.totals;
      return t("eventLog.describe.usageSummary", {
        scope: text(p.scope),
        calls: num(totals?.calls),
        tokens: num(totals?.total_tokens),
      });
    }
    case "translate_run_started":
      return t("eventLog.describe.translateStarted", { chapters: count(p.chapters), segments: text(p.total_segments) });
    case "translate_run_finished":
      return t("eventLog.describe.translateFinished", { segments: text(p.total_segments) });
    case "run_resumed":
      return t("eventLog.describe.runResumed");
    case "run_steps_started":
    case "run_steps_finished": {
      const steps = Array.isArray(p.steps)
        ? p.steps.map((step) => workflowStageLabel(text(step), text(step), t)).join(" → ")
        : text(p.steps);
      return t(event.type === "run_steps_started" ? "eventLog.describe.stepsStarted" : "eventLog.describe.stepsFinished", { steps });
    }
    case "task_paused":
      return t("eventLog.describe.taskPaused", { kind: kind(p.kind) });
    case "task_interrupted":
      return t("eventLog.describe.taskInterrupted", { kind: kind(p.kind) });
    case "task_completed":
      return t("eventLog.describe.taskCompleted", { kind: kind(p.kind) });
    case "pipeline_error":
      return t("eventLog.describe.pipelineError", { kind: kind(p.kind), error: firstLine(p.error) || "—" });
    case "batch_translated":
      return t(p.polished ? "eventLog.describe.batchPolished" : "eventLog.describe.batchTranslated", {
        chapter: ordinal(p.chapter),
        count: text(p.count),
      });
    case "batch_skipped":
      return t("eventLog.describe.batchSkipped", {
        chapter: ordinal(p.chapter),
        count: text(p.count),
        reason: lookup(BATCH_REASONS, p.reason, t),
      });
    case "batch_glossary_extracted":
    case "chapter_glossary_extracted": {
      const s = (p.summary ?? {}) as Record<string, unknown>;
      const values = {
        chapter: ordinal(p.chapter),
        count: text(p.count),
        inserted: text(s.inserted),
        conflict: text(s.conflict),
        unchanged: text(s.unchanged),
      };
      return event.type === "batch_glossary_extracted"
        ? t("eventLog.describe.batchGlossary", values)
        : t("eventLog.describe.chapterGlossary", values);
    }
    case "glossary_note_not_adopted": {
      const reasons = Object.values((p.rejections as Record<string, unknown>) ?? {})
        .map((value) => lookup(REJECTION_REASONS, value, t))
        .join(t("eventLog.listSeparator"));
      return t("eventLog.describe.noteNotAdopted", { chapter: ordinal(p.chapter), reasons: reasons || "—" });
    }
    case "glossary_history_alignment_deferred":
      return t("eventLog.describe.alignmentDeferred", {
        candidates: text(p.candidate_count),
        aligned: text(p.aligned_count),
        deferred: text(p.deferred_count),
      });
    case "annotation_alignment_completed":
      return t("eventLog.describe.annotationAligned", {
        chapter: ordinal(p.chapter),
        paragraph: ordinal(p.segment),
        count: text(p.annotations),
      });
    case "titles_translated":
      return t("eventLog.describe.titlesTranslated", { batch: text(p.batch), count: count(p.titles) });
    case "precision_batch_started":
      return t("eventLog.describe.precisionStarted", {
        chapter: ordinal(p.chapter),
        paragraph: ordinal(p.start_index),
        count: text(p.count),
      });
    case "precision_stage":
      return t("eventLog.describe.precisionStage", {
        chapter: ordinal(p.chapter),
        paragraph: ordinal(p.start_index),
        stage: text(p.stage),
      });
    case "chapter_done":
      return t("eventLog.describe.chapterDone", {
        chapter: ordinal(p.chapter),
        title: text(p.title),
        count: text(p.segment_count),
      });
    case "chapter_reviewed":
      return t("eventLog.describe.chapterReviewed", {
        chapter: ordinal(p.chapter),
        count: num(p.issueCount ?? p.issue_count),
      });
    case "review_started":
      return t("eventLog.describe.reviewStarted", { id: text(p.review_id) });
    case "review_finished":
      return t("eventLog.describe.reviewFinished", {
        status: runStatusLabel(text(p.status), t),
        issues: num(p.issue_count),
        changes: num(p.change_count),
      });
    case "review_autofix_finished":
      return t("eventLog.describe.autofixFinished", {
        status: runStatusLabel(text(p.status), t),
        applied: num(p.applied_segment_count),
        failed: num(p.failed_issue_count),
      });
    case "assembled": {
      const formats = Array.isArray(p.formats) ? p.formats.join(", ") : text(p.formats);
      return t("eventLog.describe.assembled", { formats: formats || "—" });
    }
    case "export_created":
      return t("eventLog.describe.exportCreated", { format: text(p.format).toUpperCase() });
    case "manual_translation_edited":
      return t("eventLog.describe.manualEdit", { chapter: ordinal(p.chapter), paragraph: ordinal(p.index) });
    case "chapter_title_edited":
      return t("eventLog.describe.titleEdited", { chapter: ordinal(p.chapter) });
    default:
      return event.type;
  }
}

/** Payload fields worth showing, in their saved order. Server diagnostics never reach the page. */
export function payloadEntries(payload: Record<string, unknown>): [string, unknown][] {
  return Object.entries(payload).filter(([key]) => !/traceback/i.test(key));
}

export function formatEventTime(iso: string | null | undefined, locale: Locale): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat(locale, {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(date);
}
