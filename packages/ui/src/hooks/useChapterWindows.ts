import { useCallback, useEffect, useMemo, useRef } from "react";
import { useQueries, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { api } from "../api";
import type { ChapterWindow, ParagraphUpdate, ReaderSegment } from "../model/types";
import { platform } from "../platform";

/** Paragraphs per window request; blocks are aligned to multiples of this size. */
export const WINDOW_SIZE = 32;
/** The updates endpoint accepts at most this many paragraph revisions per request. */
const UPDATE_BATCH = 256;
/** Inactive windows are dropped after this long; re-entering one checks its revisions. */
const WINDOW_GC_MS = 30_000;
/** Fallback refresh cadence while a run owns the project. */
const LIVE_REFRESH_MS = 3_000;
/** A block read this recently is already current; its first revision check can wait. */
const FRESH_MS = 2_000;

export const chapterWindowKey = (pid: string, ci: number) => ["chapter-window", pid, ci] as const;
/** Parsed-source windows (before preparation) and saved windows never share a cache entry. */
const blockKey = (pid: string, ci: number, offset: number, live: boolean) =>
  [...chapterWindowKey(pid, ci), offset, live ? "saved" : "source"] as const;

export const blockOffsetOf = (position: number) => Math.floor(position / WINDOW_SIZE) * WINDOW_SIZE;

/** Offsets of every window block of a chapter with `total` paragraphs. */
export function blockOffsets(total: number): number[] {
  const offsets: number[] = [];
  for (let offset = 0; offset < total; offset += WINDOW_SIZE) offsets.push(offset);
  return offsets;
}

/**
 * Apply conditional paragraph updates to one cached window. A patch lands only when its
 * `previous_revision` still matches the cached paragraph, so an older in-flight refresh can
 * never overwrite a newer window or a just-saved edit. Returns the same object when unchanged.
 */
export function applyParagraphUpdates(window: ChapterWindow, patches: ReadonlyMap<number, ParagraphUpdate>): ChapterWindow {
  let modified = false;
  let savedDelta = 0;
  const segments = window.segments.map((segment) => {
    const patch = patches.get(segment.index);
    if (!patch || patch.previous_revision !== segment.revision) return segment;
    modified = true;
    // null means untranslated; a saved empty string still counts as saved.
    savedDelta += Number(patch.target !== null) - Number(segment.target !== null);
    return { ...segment, target: patch.target, target_before_polish: patch.target_before_polish, revision: patch.revision };
  });
  return modified ? { ...window, segments, saved_count: window.saved_count + savedDelta } : window;
}

/** Cached windows of one chapter in one mode (saved or parsed source). */
const windowFilter = (pid: string, ci: number, live: boolean) => ({
  queryKey: chapterWindowKey(pid, ci),
  predicate: (query: { queryKey: readonly unknown[] }) => query.queryKey[4] === (live ? "saved" : "source"),
});

function cachedWindows(client: QueryClient, pid: string, ci: number, live: boolean): ChapterWindow[] {
  return client.getQueriesData<ChapterWindow>(windowFilter(pid, ci, live)).flatMap(([, window]) => (window ? [window] : []));
}

export type ChapterWindows = {
  /** Block 0: chapter title, paragraph total and saved count. */
  head: ChapterWindow | undefined;
  headError: unknown;
  reloadHead: () => void;
  /** Loaded paragraphs of the requested blocks, keyed by block offset. */
  blocks: ReadonlyMap<number, ReaderSegment[]>;
  /** Requested blocks still waiting for their first answer. */
  pending: ReadonlySet<number>;
  /** First failed block read, with a retry that re-requests every failed block. */
  blockError: unknown;
  retryBlocks: () => void;
  /** Resolve a paragraph's block (reading the window around it when it is not cached yet). */
  locate: (segmentIndex: number) => Promise<{ offset: number; position: number }>;
  /** Conditionally refresh the given paragraphs' targets (after an edit or a conflict). */
  refreshParagraphs: (indices: number[]) => Promise<void>;
};

/**
 * Bounded chapter windows for the continuous reader. Only the blocks the reader asks for are
 * read; each is cached under `["chapter-window", pid, ci, offset, mode]` and dropped once it has
 * been out of view for a while. Source text is read once per block: while a run is active,
 * whenever a block re-enters the request set, and when anyone invalidates `["chapter-window",
 * pid]` (progress frames), only changed targets are fetched through the revision-conditional
 * updates endpoint and patched into the cache.
 */
export function useChapterWindows(
  pid: string,
  ci: number,
  { offsets, busy, live }: { offsets: readonly number[]; busy: boolean; live: boolean },
): ChapterWindows {
  const client = useQueryClient();
  const loadBlock = useCallback(
    async (offset: number, signal?: AbortSignal): Promise<ChapterWindow> => {
      const key = blockKey(pid, ci, offset, live);
      const cached = client.getQueryData<ChapterWindow>(key);
      if (!live || !cached) return api.chapterWindow(pid, ci, offset, WINDOW_SIZE, undefined, signal);
      // A refetch of a cached block (an invalidation) re-reads targets, never the source text.
      const known = cached.segments.map(({ index, revision }) => ({ index, revision }));
      const changed = await api.chapterUpdates(pid, ci, known, signal);
      const latest = client.getQueryData<ChapterWindow>(key) ?? cached;
      return applyParagraphUpdates(latest, new Map(changed.map((update) => [update.index, update])));
    },
    [client, pid, ci, live],
  );

  const head = useQuery({
    queryKey: blockKey(pid, ci, 0, live),
    queryFn: ({ signal }) => loadBlock(0, signal),
    staleTime: Infinity,
    gcTime: WINDOW_GC_MS,
  });

  const requested = useMemo(() => [...new Set(offsets)].filter((offset) => offset !== 0).sort((a, b) => a - b), [offsets]);
  const queries = useQueries({
    queries: requested.map((offset) => ({
      queryKey: blockKey(pid, ci, offset, live),
      queryFn: ({ signal }: { signal: AbortSignal }) => loadBlock(offset, signal),
      staleTime: Infinity,
      gcTime: WINDOW_GC_MS,
    })),
  });

  const blocks = new Map<number, ReaderSegment[]>();
  const pending = new Set<number>();
  if (head.data) blocks.set(0, head.data.segments);
  else if (head.isPending) pending.add(0);
  let blockError: unknown = null;
  requested.forEach((offset, position) => {
    const query = queries[position];
    if (query?.data) blocks.set(offset, query.data.segments);
    else if (query?.error) blockError ??= query.error;
    else pending.add(offset);
  });

  const refresh = useCallback(
    async (indices: number[], signal?: AbortSignal) => {
      if (!live || indices.length === 0) return;
      const wanted = new Set(indices);
      // Read revisions from the cache at call time: an edit may have patched it after render.
      const known = cachedWindows(client, pid, ci, live)
        .flatMap((window) => window.segments)
        .filter((segment) => wanted.has(segment.index))
        .map(({ index, revision }) => ({ index, revision }));
      const changed: ParagraphUpdate[] = [];
      for (let start = 0; start < known.length; start += UPDATE_BATCH) {
        changed.push(...(await api.chapterUpdates(pid, ci, known.slice(start, start + UPDATE_BATCH), signal)));
      }
      if (signal?.aborted || changed.length === 0) return;
      const patches = new Map(changed.map((update) => [update.index, update]));
      client.setQueriesData<ChapterWindow>(windowFilter(pid, ci, live), (window) =>
        window ? applyParagraphUpdates(window, patches) : window,
      );
    },
    [client, pid, ci, live],
  );

  // Watch the loaded blocks the reader currently shows. A block entering this set (scrolled
  // back into view from the cache) gets one revision check; while busy the check repeats.
  const watched = [...blocks.keys()].filter((offset) => offsets.includes(offset)).sort((a, b) => a - b);
  const watchedRef = useRef(watched);
  watchedRef.current = watched;
  const watchedIndices = useCallback(() => {
    const keep = new Set(watchedRef.current);
    const now = Date.now();
    const fresh = (offset: number) => now - (client.getQueryState(blockKey(pid, ci, offset, live))?.dataUpdatedAt ?? 0) < FRESH_MS;
    return cachedWindows(client, pid, ci, live)
      .filter((window) => keep.has(window.offset) && !fresh(window.offset))
      .flatMap((window) => window.segments.map((segment) => segment.index));
  }, [client, pid, ci, live]);

  const updates = useQuery({
    queryKey: ["chapter-updates", pid, ci, watched],
    queryFn: async ({ signal }) => {
      await refresh(watchedIndices(), signal);
      return Date.now();
    },
    enabled: live && watched.length > 0,
    staleTime: Infinity,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchInterval: busy ? platform().progressInterval(false, LIVE_REFRESH_MS) : false,
  });
  const refetchUpdates = updates.refetch;

  // A run that just ended (or a host returning to the foreground) may have saved targets the
  // last poll missed: check once more.
  const wasBusy = useRef(busy);
  useEffect(() => {
    if (wasBusy.current && !busy) void refetchUpdates();
    wasBusy.current = busy;
  }, [busy, refetchUpdates]);
  useEffect(() => {
    const activity = platform().activity;
    return activity.subscribe(() => {
      if (activity.isForeground()) void refetchUpdates();
    });
  }, [refetchUpdates]);

  const locate = useCallback(
    async (segmentIndex: number) => {
      for (const window of cachedWindows(client, pid, ci, live)) {
        const hit = window.segments.find((segment) => segment.index === segmentIndex);
        if (hit) return { offset: blockOffsetOf(hit.position), position: hit.position };
      }
      const window = await api.chapterWindow(pid, ci, 0, WINDOW_SIZE, segmentIndex);
      // `around` aligns the window to the same block grid, so it seeds that block's cache entry.
      client.setQueryData(blockKey(pid, ci, window.offset, live), { ...window, position: null });
      return { offset: window.offset, position: window.position ?? window.offset };
    },
    [client, pid, ci, live],
  );

  const refreshParagraphs = useCallback(
    async (indices: number[]) => {
      // A poll started before the edit cannot race the authoritative post-save read.
      await client.cancelQueries({ queryKey: ["chapter-updates", pid, ci] });
      await refresh(indices);
    },
    [client, pid, ci, refresh],
  );

  const retryBlocks = useCallback(() => {
    for (const query of queries) if (query.error) void query.refetch();
  }, [queries]);

  return {
    head: head.data,
    headError: head.error,
    reloadHead: () => void head.refetch(),
    blocks,
    pending,
    blockError,
    retryBlocks,
    locate,
    refreshParagraphs,
  };
}
