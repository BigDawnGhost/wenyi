import { useCallback, useMemo } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, isProjectBusy } from "../api";
import { toast } from "../components/Toast/Toast";
import { useI18n, type MessageKey } from "../i18n";
import { workflowStageLabel } from "../i18n/labels";
import { errorMessage } from "../lib/error-codes";
import type { ChapterSummary, ProjectDetail, Workflow, WorkflowOut } from "../model/types";
import type { Translator } from "../model/usage";
import { IN_RUN_STATUSES, stagePhase, taskControl, workflowPhases, type TaskAction } from "../model/workflowPhases";
import type { AsyncState } from "./useAsync";
import {
  chaptersQuery,
  isTextProgressLabel,
  projectQuery,
  topicKey,
  useLiveProgress,
  workflowQuery,
  type LiveProgress,
  type ProgressFrame,
} from "./useProgress";

/** Query key shared by every reader of one project's run state. */
export const workflowKey = (pid: string) => workflowQuery(pid).queryKey;

const ACTIVE_JOB_STATUSES = new Set(["queued", "running"]);

export interface WorkflowFacts {
  saved: WorkflowOut;
  project: Pick<ProjectDetail, "status" | "initialized" | "error" | "total_word_count"> | undefined;
  /** Undefined while the chapter list is unknown; the translation phase then carries no counts. */
  chapters: Pick<ChapterSummary, "word_count" | "target_word_count">[] | undefined;
  live: LiveProgress;
}

/**
 * Combine the saved `/workflow` answer with the live socket: the three book phases, the run's
 * translated stage line and its readable failure. Pure, so it can be tested without a socket.
 */
export function deriveWorkflow({ saved, project, chapters, live }: WorkflowFacts, t: Translator): Workflow {
  const cached = (saved.progress ?? null) as ProgressFrame | null;
  const frame = live.frame;
  const cachedIsNewer =
    typeof cached?.updated_at === "string" &&
    Boolean(frame?.updated_at) &&
    Date.parse(cached.updated_at) > Date.parse(frame?.updated_at ?? "");
  const latest = frame?.run_id && frame.run_id === saved.run_id && frame.label && !cachedIsNewer ? frame : cached;
  // A run that started and has not finished, whether or not it reported a stage.
  const inRun = IN_RUN_STATUSES.includes(saved.status);
  const active = saved.status === "running";
  const current = inRun ? latest : null;

  const label = current?.label ? String(current.label) : null;
  const textLabel = isTextProgressLabel(current?.payload);
  // Body translation reports a bare chapter title, which says nothing about what it is.
  const stageLabel = !label
    ? null
    : textLabel
      ? t("workflowPanel.currentChapter", { title: label })
      : workflowStageLabel(label, label, t);
  const total = Number(current?.total);
  const done = Number(current?.done) || 0;
  // Translation counts whole-book paragraphs, which its phase already shows.
  const stageCount =
    label && total > 0 && stagePhase(label, textLabel) !== "translation" ? t("workflow.stageCount", { done, total }) : null;

  const segments = chapters
    ? {
        done: chapters.reduce((sum, chapter) => sum + (chapter.target_word_count || 0), 0),
        total: chapters.reduce((sum, chapter) => sum + (chapter.word_count || 0), 0) || project?.total_word_count || 0,
      }
    : null;
  const phases = workflowPhases({
    kind: saved.kind,
    status: saved.status,
    stages: saved.stages,
    stage: current ? { label: label ?? undefined, textLabel, done, total } : null,
    initialized: Boolean(project?.initialized),
    segments,
    projectStatus: project?.status,
  });

  // One reason. The failure frame names it by code in the interface language, but only for the run
  // it ended; the project's saved reason also covers a pause, an interruption or a rejected start.
  const runFailure = saved.status === "error" && live.failure?.run_id === saved.run_id ? live.failure : null;
  const reason = runFailure ?? (project?.error || null);
  const error = reason ? errorMessage(reason, t) : null;
  const stageText = stageLabel ?? (active ? t("workflowPanel.waitingForProgressUpdates") : null);
  const stage = reason
    ? null
    : inRun
      ? stageText && stageCount
        ? t("overview.stageWithCount", { stage: stageText, count: stageCount })
        : stageText
      : saved.status === "queued"
        ? t("common.queued")
        : null;
  return { ...saved, phases, error, stage };
}

const settled = (query: { data: unknown; error: unknown }) => query.data !== undefined || Boolean(query.error);

/**
 * The active project's workflow: the saved `/workflow` answer plus the three book phases, the live
 * stage line and the run's failure. Polling and socket refreshes belong to `ProgressSubscription`;
 * this hook only reads, so any number of components can call it.
 */
export function useWorkflow(pid: string): AsyncState<Workflow> & { busy: boolean } {
  const { t } = useI18n();
  const client = useQueryClient();
  const enabled = Boolean(pid);
  const live = useLiveProgress(pid);
  const saved = useQuery({ ...workflowQuery(pid), enabled });
  const project = useQuery({ ...projectQuery(pid), enabled });
  const chapters = useQuery({ ...chaptersQuery(pid), enabled: enabled && project.data !== undefined });

  // Held until the counts arrive too, so a finished book does not flash "pending" before its checks.
  const ready = saved.data !== undefined && settled(project) && (settled(chapters) || Boolean(project.error));
  // Stable between reads, so callers may depend on it in effects.
  const data = useMemo(
    () =>
      ready && saved.data
        ? deriveWorkflow({ saved: saved.data, project: project.data, chapters: chapters.data, live }, t)
        : undefined,
    [ready, saved.data, project.data, chapters.data, live, t],
  );
  const error = saved.error ?? project.error ?? chapters.error ?? null;
  const busy = isProjectBusy(project.data?.status) || ACTIVE_JOB_STATUSES.has(saved.data?.status ?? "");

  const { refetch: refetchSaved } = saved;
  const { refetch: refetchProject } = project;
  const { refetch: refetchChapters } = chapters;
  const reload = useCallback(() => {
    void refetchSaved();
    void refetchProject();
    void refetchChapters();
  }, [refetchSaved, refetchProject, refetchChapters]);
  const setData = useCallback(
    (updater: Workflow | ((prev: Workflow | undefined) => Workflow)) => {
      const next = typeof updater === "function" ? updater(data) : updater;
      // Only the saved answer is cached; phases, stage and error are derived on every read.
      const { phases: _phases, error: _error, stage: _stage, ...out } = next;
      client.setQueryData<WorkflowOut>(workflowKey(pid), out);
    },
    [client, pid, data],
  );

  return {
    data,
    loading: enabled && data === undefined && !error,
    fetching: saved.isFetching || project.isFetching || chapters.isFetching,
    error,
    reload,
    setData,
    busy,
  };
}

const ACTION_LABELS: Record<TaskAction, MessageKey> = {
  translate: "common.startTranslation",
  pause: "progress.pause",
  resume: "progress.resumeTask",
};

/**
 * The project's single start / pause / resume control. Any surface that offers it (the overview's
 * floating key, the status button) shares this hook, so both refuse a second press the same way.
 */
export function useTaskControl(pid: string) {
  const { t } = useI18n();
  const client = useQueryClient();
  const { busy } = useWorkflow(pid);
  const project = useQuery({ ...projectQuery(pid), enabled: Boolean(pid) });
  const control = taskControl(project.data, busy);
  const mutation = useMutation({
    mutationFn: (action: TaskAction): Promise<unknown> => api[action](pid),
    onSuccess: (_answer, action) => {
      // The status follows the press at once rather than at the next poll.
      for (const topic of ["project", "projects", "workflow", "chapters", "stats"] as const)
        void client.invalidateQueries({ queryKey: topicKey(topic, pid) });
      toast.success(t(action === "pause" ? "progress.pauseRequested" : "progress.taskSubmitted"));
    },
    onError: (error) => toast.error(errorMessage(error, t)),
  });
  const pending = mutation.isPending || Boolean(control?.stopping);
  const run = useCallback(() => {
    if (control && !pending) mutation.mutate(control.action);
  }, [control, pending, mutation]);
  return {
    /** Null when the project offers no control (finished, parsing, or without a parsed source). */
    action: control?.action ?? null,
    label: control ? t(ACTION_LABELS[control.action]) : null,
    pending,
    run,
  };
}
