import { useEffect, useRef } from "react";
import { useQuery, useQueryClient, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { api, isProjectBusy } from "../api";
import type { ChapterSummary, ProjectDetail, WorkflowOut } from "../model/types";
import { platform } from "../platform";

/** One frame of `/ws/projects/{pid}/progress`. */
export interface ProgressFrame {
  /** snapshot | stats | state | final | error | heartbeat | log | term | the run kind (translation, review…) */
  kind: string;
  run_id?: string | null;
  project_id?: string;
  done?: number;
  total?: number;
  label?: string;
  updated_at?: string;
  elapsed_seconds?: number;
  /** A terminal failure carries the same envelope the HTTP API uses. */
  code?: string;
  message?: string;
  payload?: Record<string, unknown> | null;
  project?: Record<string, unknown>;
  chapters?: unknown[];
}

/** What the socket last said about one project. */
export interface LiveProgress {
  /** Latest stage frame of the current run. */
  frame: ProgressFrame | null;
  /** The run's terminal failure, kept apart so the last stage's counts stay readable. */
  failure: ProgressFrame | null;
  connected: boolean;
}

const IDLE: LiveProgress = { frame: null, failure: null, connected: false };

/** Saved topics a run can change; each names a query key prefix `[topic, pid]`. */
export type ProgressTopic =
  | "project"
  | "projects"
  | "chapters"
  | "chapter-window"
  | "workflow"
  | "stats"
  | "review-runs"
  | "chapter-issues"
  | "events"
  | "exports"
  | "terms"
  | "conflicts"
  | "analysis"
  | "segment-history";

/** Every topic, reconciled when a run starts, ends or the socket reconnects. */
export const ALL_TOPICS: readonly ProgressTopic[] = [
  "project",
  "projects",
  "chapters",
  "chapter-window",
  "workflow",
  "stats",
  "review-runs",
  "chapter-issues",
  "events",
  "exports",
  "terms",
  "conflicts",
  "analysis",
  "segment-history",
];

/** The project list has no project in its key. */
export const topicKey = (topic: ProgressTopic, pid: string): QueryKey => (topic === "projects" ? ["projects"] : [topic, pid]);

/** Query definitions shared by the subscription and every reader of a project's run state. */
export const progressKey = (pid: string) => ["progress", pid] as const;
export const projectQuery = (pid: string) => ({ queryKey: ["project", pid] as const, queryFn: () => api.getProject(pid) });
export const workflowQuery = (pid: string) => ({ queryKey: ["workflow", pid] as const, queryFn: () => api.getWorkflow(pid) });
export const chaptersQuery = (pid: string) => ({ queryKey: ["chapters", pid] as const, queryFn: () => api.listChapters(pid) });

/** Literal progress text (a chapter title) is not a stage key, even if the strings are identical. */
export function isTextProgressLabel(payload: unknown): boolean {
  return typeof payload === "object" && payload !== null && "label_kind" in payload && payload.label_kind === "text";
}

/**
 * Saved data a stage frame of this kind can change. Stage labels are already in the frame, so
 * plain progress changes nothing saved; completion and reconnection still reconcile everything.
 */
export function changedTopics(kind: string): ProgressTopic[] {
  switch (kind) {
    case "progress":
    case "pipeline":
      return [];
    case "translation":
    case "batch":
      return ["chapters", "chapter-window", "stats"];
    case "chapter":
      return ["project", "chapters", "chapter-window", "stats"];
    case "parse":
    case "prepare":
      return ["project", "projects", "chapters", "analysis"];
    case "review":
      return ["workflow", "review-runs", "chapter-issues"];
    case "term":
      return ["terms", "conflicts"];
    case "log":
      return ["events"];
    default:
      return ["workflow"];
  }
}

const PROJECT_FIELDS = ["id", "name", "status", "initialized", "title", "fmt", "source_lang", "target_lang", "available", "error"];
const CHAPTER_FIELDS = ["index", "title", "title_translated", "status", "word_count", "target_word_count"];

function fieldsDiffer(saved: Record<string, unknown>, snapshot: Record<string, unknown>, fields: string[]) {
  return fields.some((key) => key in snapshot && saved[key] !== snapshot[key]);
}

/** Whether a socket snapshot shows saved state the HTTP reads may have missed. */
export function snapshotDiffers(
  project: Record<string, unknown> | undefined,
  chapters: Record<string, unknown>[] | undefined,
  snapshot: ProgressFrame,
): boolean {
  const changedProject = Boolean(project && snapshot.project && fieldsDiffer(project, snapshot.project, PROJECT_FIELDS));
  const incoming = snapshot.chapters;
  const changedChapters = Boolean(
    chapters &&
      incoming &&
      (chapters.length !== incoming.length ||
        incoming.some(
          (entry, index) =>
            !entry || typeof entry !== "object" || fieldsDiffer(chapters[index], entry as Record<string, unknown>, CHAPTER_FIELDS),
        )),
  );
  return changedProject || changedChapters;
}

/** How long a connection may stay silent before it is treated as dead.
 *
 * The server sends a heartbeat when nothing else is happening, so silence means the socket is gone
 * in a way `onclose` never reported: a dropped network path, a suspended host or a forgotten proxy.
 */
const WATCHDOG_MS = 60_000;
/** Batch traffic is coalesced into one refresh per window. */
const COALESCE_MS = 500;
/** Polling while a run owns the project, used when no socket carries its frames. */
const PROJECT_POLL_MS = 2500;
const CHAPTERS_POLL_MS = 3000;
const ACTIVE_JOB_STATUSES = new Set(["queued", "running"]);

/** Re-read every active query of these topics, then once more for reads already in flight. */
function reconcile(client: QueryClient, pid: string, topics: readonly ProgressTopic[], stopped: () => boolean) {
  const { isForeground } = platform().activity;
  for (const topic of topics) {
    const filters = { queryKey: topicKey(topic, pid) };
    const active = client.getQueryCache().findAll({ ...filters, type: "active" });
    // Inactive cached pages become stale too, without fetching them.
    void client.invalidateQueries({ ...filters, refetchType: "none" });
    for (const query of active) {
      const wasFetching = query.state.fetchStatus === "fetching";
      const exact = { queryKey: query.queryKey, exact: true, type: "active" as const };
      void client.refetchQueries(exact, { cancelRefetch: false }).then(() => {
        // An in-flight read may hold the penultimate batch. Finish it, then read the final state.
        if (wasFetching && !stopped() && isForeground()) return client.refetchQueries(exact, { cancelRefetch: false });
      });
    }
  }
}

/** The socket's latest word on one project, shared by every component through the query cache. */
export function useLiveProgress(pid: string): LiveProgress {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: progressKey(pid),
    // Written only by the subscription; reading never asks the server.
    queryFn: () => client.getQueryData<LiveProgress>(progressKey(pid)) ?? IDLE,
    enabled: false,
    staleTime: Infinity,
  });
  return query.data ?? IDLE;
}

/** The host's polling interval for a value a socket frame does not repeat, or false when idle. */
export function useProgressInterval(pid: string, fallback: number, enabled: boolean): number | false {
  const { connected } = useLiveProgress(pid);
  return enabled ? platform().progressInterval(connected, fallback) : false;
}

/**
 * Subscribe to one project's progress socket. This is the single place that turns live frames into
 * refreshed queries, and it owns the polling of the project, its workflow and its chapters while a
 * run is active (the socket only says that something changed). Mount it once, for the active
 * project only, through `<ProgressSubscription projectId={…} />`.
 */
export function useProgress(pid: string): void {
  const client = useQueryClient();
  const { connected } = useLiveProgress(pid);
  const interval = (fallback: number) => platform().progressInterval(connected, fallback);

  const project = useQuery({
    ...projectQuery(pid),
    enabled: Boolean(pid),
    refetchInterval: (query) => (isProjectBusy(query.state.data?.status) ? interval(PROJECT_POLL_MS) : false),
  });
  const projectBusy = isProjectBusy(project.data?.status);
  useQuery({
    ...workflowQuery(pid),
    enabled: Boolean(pid),
    refetchInterval: (query) =>
      projectBusy || ACTIVE_JOB_STATUSES.has(query.state.data?.status ?? "") ? interval(PROJECT_POLL_MS) : false,
  });
  useQuery({
    ...chaptersQuery(pid),
    enabled: Boolean(pid) && project.data !== undefined,
    refetchInterval: projectBusy ? interval(CHAPTERS_POLL_MS) : false,
  });

  // A run that leaves the project reconciles every saved snapshot it may have changed; any status
  // change also refreshes the project list, whose rows show it.
  const status = project.data?.status;
  const previous = useRef({ pid, status });
  useEffect(() => {
    const before = previous.current;
    previous.current = { pid, status };
    if (before.pid !== pid || before.status === status || status === undefined) return;
    if (!platform().activity.isForeground()) return;
    let stopped = false;
    if (isProjectBusy(before.status) && !isProjectBusy(status)) reconcile(client, pid, ALL_TOPICS, () => stopped);
    else void client.invalidateQueries({ queryKey: topicKey("projects", pid) });
    return () => {
      stopped = true;
    };
  }, [pid, status, client]);

  useEffect(() => {
    const setLive = (patch: Partial<LiveProgress>) =>
      client.setQueryData<LiveProgress>(progressKey(pid), (prev) => ({ ...(prev ?? IDLE), ...patch }));
    setLive(IDLE);
    if (!pid) return;
    let socket: WebSocket | null = null;
    let backoff = 500;
    let stopped = false;
    let opened = false;
    let lastMessageAt = Date.now();
    let reconnect: ReturnType<typeof setTimeout> | undefined;
    let refresh: ReturnType<typeof setTimeout> | undefined;
    let snapshotFallback: ReturnType<typeof setTimeout> | undefined;
    const pending = new Set<ProgressTopic>();
    const trailing = new Set<string>();
    const { isForeground } = platform().activity;

    const flush = (force = false) => {
      clearTimeout(refresh);
      refresh = undefined;
      const topics = [...pending];
      pending.clear();
      if (!isForeground()) return;
      for (const topic of topics) {
        const filters = { queryKey: topicKey(topic, pid) };
        // React Query cannot replace an initial fetch that has no cached data. A terminal event
        // must follow that read instead of accepting its older answer.
        const initial = force
          ? client
              .getQueryCache()
              .findAll({ ...filters, type: "active" })
              .filter(
                (query) =>
                  query.state.data === undefined && query.state.fetchStatus === "fetching" && !trailing.has(query.queryHash),
              )
          : [];
        initial.forEach((query) => trailing.add(query.queryHash));
        void client.invalidateQueries(filters, { cancelRefetch: force }).then(() => {
          for (const query of initial) {
            trailing.delete(query.queryHash);
            if (!stopped && isForeground())
              void client.refetchQueries({ queryKey: query.queryKey, exact: true, type: "active" });
          }
        });
      }
    };
    const invalidate = (topics: readonly ProgressTopic[], force = false) => {
      if (!isForeground()) return;
      topics.forEach((topic) => pending.add(topic));
      // Batch traffic is coalesced; completion, failure and reconnection are not.
      if (force) flush(true);
      else if (refresh === undefined) refresh = setTimeout(() => flush(), COALESCE_MS);
    };
    const unsubscribeActivity = platform().activity.subscribe(() => {
      if (isForeground()) return;
      // A brief hide/restore must not leave a pre-hide refresh competing with the host's
      // foreground reconciliation.
      clearTimeout(refresh);
      refresh = undefined;
      pending.clear();
    });

    const handle = (incoming: ProgressFrame, ws: WebSocket, snapshot: { received: boolean }) => {
      // Only proves liveness; there is no state to show or refetch.
      if (incoming.kind === "heartbeat") return;
      if (incoming.kind === "snapshot") {
        if (incoming.project?.id !== pid || snapshot.received) return;
        snapshot.received = true;
        clearTimeout(snapshotFallback);
        // Reconnect reads can also precede the server-side subscription. Never put a partial
        // socket project into the complete HTTP cache: compare only, after those reads settle.
        const reads = ["project", "chapters"].map((topic) => client.getQueryCache().find({ queryKey: [topic, pid], exact: true }));
        void Promise.all(
          reads.map((query) => (query?.state.fetchStatus === "fetching" ? query.promise?.catch(() => {}) : undefined)),
        ).then(() => {
          if (stopped || ws !== socket || !isForeground()) return;
          const saved = client.getQueryData<ProjectDetail>(["project", pid]) as Record<string, unknown> | undefined;
          const chapters = client.getQueryData<ChapterSummary[]>(["chapters", pid]) as Record<string, unknown>[] | undefined;
          if (snapshotDiffers(saved, chapters, incoming)) invalidate(ALL_TOPICS, true);
        });
        return;
      }
      if (incoming.project_id !== pid) return;
      const workflow = client.getQueryData<WorkflowOut>(["workflow", pid]);
      if (!incoming.run_id || (workflow?.run_id && incoming.run_id !== workflow.run_id)) {
        // A frame of a run this client has not read yet: learn about the run first.
        invalidate(["project", "workflow"]);
        return;
      }
      if (incoming.kind === "stats") {
        invalidate(["stats"]);
      } else if (incoming.kind === "error") {
        // The frame is the only place the reason survives: the saved project row keeps a status,
        // not the code the run failed with.
        invalidate(["project", "projects", "workflow"], true);
        setLive({
          failure: {
            kind: "error",
            project_id: incoming.project_id,
            run_id: incoming.run_id,
            code: incoming.code,
            message: incoming.message,
          },
        });
      } else if (incoming.kind === "state" || incoming.kind === "final") {
        invalidate(ALL_TOPICS, true);
      } else {
        setLive({ frame: incoming });
        const topics = changedTopics(incoming.kind);
        if (topics.length) invalidate(topics);
      }
    };

    const connect = () => {
      if (stopped) return;
      const ws = platform().connectProgress(pid);
      const firstConnection = !opened;
      const snapshot = { received: false };
      socket = ws;
      ws.onopen = () => {
        if (stopped || ws !== socket) return;
        opened = true;
        platform().authenticateProgress(ws);
        // A stale failure belongs to the connection that reported it.
        setLive({ connected: true, frame: null, failure: null });
        lastMessageAt = Date.now();
        backoff = 500;
        if (firstConnection) {
          // The initial HTTP reads and the authenticated snapshot usually agree; keep the
          // reconciliation for older or silent servers, even on idle pages.
          snapshotFallback = setTimeout(() => invalidate(ALL_TOPICS, true), 1000);
        } else {
          invalidate(ALL_TOPICS, true);
        }
      };
      ws.onmessage = (event: MessageEvent) => {
        if (stopped || ws !== socket) return;
        // Anything at all proves the link is alive, including frames filtered out below.
        lastMessageAt = Date.now();
        // Keep the subscription, but do not render or refetch for background events. The host
        // reconciles saved snapshots when the window returns to the foreground.
        if (!isForeground()) return;
        try {
          const incoming = JSON.parse(String(event.data)) as ProgressFrame;
          if (!incoming || typeof incoming.kind !== "string") return;
          handle(incoming, ws, snapshot);
        } catch (error) {
          // A frame this client cannot read is a defect worth recording, but it must not stop a
          // socket that still delivers usable frames.
          platform().capabilities.diagnostics?.reportDiagnostic?.("ws.message", error);
        }
      };
      ws.onclose = () => {
        if (stopped || ws !== socket) return;
        clearTimeout(snapshotFallback);
        setLive({ connected: false, frame: null, failure: null });
        reconnect = setTimeout(connect, Math.min(backoff, 5000));
        backoff *= 2;
      };
      ws.onerror = () => ws.close();
    };
    connect();
    // Closing is enough: onclose already backs off and reconnects.
    const watchdog = setInterval(() => {
      if (stopped || !socket) return;
      // A background host is expected to be silent and reconciles saved state when it returns;
      // reconnecting here would undo that contract.
      if (!isForeground()) {
        lastMessageAt = Date.now();
        return;
      }
      if (Date.now() - lastMessageAt >= WATCHDOG_MS) socket.close();
    }, WATCHDOG_MS / 2);
    return () => {
      stopped = true;
      unsubscribeActivity();
      clearTimeout(reconnect);
      clearTimeout(refresh);
      clearTimeout(snapshotFallback);
      clearInterval(watchdog);
      socket?.close();
      setLive(IDLE);
    };
  }, [pid, client]);
}

/** Renders nothing; mount once beside the views with the active project's id. */
export function ProgressSubscription({ projectId }: { projectId: string }) {
  useProgress(projectId);
  return null;
}
