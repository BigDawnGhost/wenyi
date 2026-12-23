import { translate, useI18n, type MessageKey } from "../../i18n";
import { Badge, type BadgeTone } from "../Badge/Badge";

type Translator = (key: MessageKey, values?: Record<string, unknown>) => string;

/** Presentation of project, workflow and run statuses; the codes themselves stay API identifiers. */
const PROJECT: Record<string, { tone: BadgeTone; label: MessageKey }> = {
  idle: { tone: "neutral", label: "shell.status.notStarted" },
  pending: { tone: "neutral", label: "shell.status.notStarted" },
  not_started: { tone: "neutral", label: "shell.status.notStarted" },
  created: { tone: "neutral", label: "api.created" },
  uploaded: { tone: "neutral", label: "api.uploaded" },
  ready: { tone: "neutral", label: "api.ready" },
  prepared: { tone: "success", label: "api.prepared" },
  parsing: { tone: "info", label: "api.parsing" },
  queued: { tone: "info", label: "common.queued" },
  running: { tone: "info", label: "common.running" },
  preparing: { tone: "info", label: "api.preparing" },
  translating: { tone: "info", label: "api.translating" },
  reviewing: { tone: "info", label: "review.reviewing" },
  autofixing: { tone: "info", label: "api.applyingAutofixes" },
  postprocessing: { tone: "info", label: "shell.status.postprocessing" },
  pausing: { tone: "warning", label: "shell.status.pausing" },
  paused: { tone: "warning", label: "common.paused" },
  interrupted: { tone: "warning", label: "common.interrupted" },
  done: { tone: "success", label: "common.completed" },
  completed: { tone: "success", label: "common.completed" },
  reviewed: { tone: "accent", label: "shell.status.reviewed" },
  error: { tone: "danger", label: "shell.status.error" },
  failed: { tone: "danger", label: "common.failed" },
};

const CHAPTER: Record<string, { tone: BadgeTone; label: MessageKey }> = {
  pending: { tone: "neutral", label: "status.awaitingTranslation" },
  translating: { tone: "info", label: "api.translating" },
  done: { tone: "success", label: "shell.status.chapterDone" },
  reviewed: { tone: "accent", label: "shell.status.reviewed" },
  error: { tone: "danger", label: "shell.status.error" },
  failed: { tone: "danger", label: "common.failed" },
};

function label(table: typeof PROJECT, status: string, t: Translator): string {
  const meta = table[status];
  if (meta) return t(meta.label);
  // An unfamiliar code stays visible verbatim until it gets a translation.
  return status || t("status.unknown");
}

/**
 * Localized label for a persisted workflow/project/run status. Pass the component's `t` so the
 * text follows a language switch; without it the current interface language is used.
 */
export function projectStatusText(status: string, t: Translator = translate): string {
  return label(PROJECT, status, t);
}

export function chapterStatusText(status: string, t: Translator = translate): string {
  return label(CHAPTER, status, t);
}

export type StatusTone = "error" | "warning" | "done" | "active" | "idle";

const ACTIVE_STATUSES = new Set(["translating", "preparing", "parsing", "queued", "reviewing", "autofixing", "postprocessing", "running"]);

/**
 * Tonal family shared by the project-bar status key and the sidebar book mark. A recorded error
 * wins over the raw project status, so a failed run always reads as an error.
 */
export function statusTone(status: string, problem?: string | null): StatusTone {
  if (problem || status === "error" || status === "failed") return "error";
  if (status === "paused" || status === "pausing" || status === "interrupted") return "warning";
  if (status === "done" || status === "reviewed" || status === "completed") return "done";
  if (ACTIVE_STATUSES.has(status)) return "active";
  return "idle";
}

/** Status badge for a project or workflow status string as returned by the API. */
export function ProjectStatusBadge({ status }: { status: string }) {
  const { t } = useI18n();
  return <Badge tone={PROJECT[status]?.tone ?? "neutral"}>{projectStatusText(status, t)}</Badge>;
}

export function ChapterStatusBadge({ status }: { status: string }) {
  const { t } = useI18n();
  return <Badge tone={CHAPTER[status]?.tone ?? "neutral"}>{chapterStatusText(status, t)}</Badge>;
}
