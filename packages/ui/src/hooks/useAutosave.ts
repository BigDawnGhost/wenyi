import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { toast } from "../components/Toast/Toast";
import { useI18n } from "../i18n";
import { errorMessage, isErrorEnvelope } from "../lib/error-codes";

/** Prose saves this long after typing stops: each saved paragraph adds a history entry. */
export const PROSE_PAUSE_MS = 5_000;
/** A save refused because a run owns the project is tried again after this long. */
const BUSY_RETRY_MS = 3_000;
/** Give up laying an edit over newer saved values after this many rounds in a row. */
const MAX_REBASES = 5;

/** Names one draft for the session: area, owning project ("" for global settings), item. */
export type DraftKey = readonly [area: string, project: string, ...item: (string | number)[]];

/** Thrown by a `save` whose target changed since the edit began; carries the newest saved value. */
export class SaveConflict extends Error {
  readonly latest: unknown;
  constructor(latest?: unknown) {
    super("save_conflict");
    this.name = "SaveConflict";
    this.latest = latest;
  }
}

type Entry<T> = {
  /** The saved value this edit started from. */
  base: T;
  draft: T;
  /** The base before the last save. The page shows it until its own data catches up. */
  previous?: T;
  unsaved: boolean;
  saving: boolean;
  conflict: boolean;
  error?: unknown;
};

/**
 * Edits that are not on the server yet, kept for the session so leaving a view, or a save that
 * fails after leaving it, never drops them. They stay in memory: drafts are project data and
 * must not reach browser storage.
 */
class DraftStore {
  private readonly entries = new Map<string, Entry<unknown>>();
  private readonly watchers = new Map<string, Set<() => void>>();
  private readonly observers = new Set<() => void>();
  /** Save requests of the mounted editors, for a window that is about to close. */
  readonly leaving = new Set<() => void>();

  get<T>(id: string) {
    return this.entries.get(id) as Entry<T> | undefined;
  }

  set<T>(id: string, entry: Entry<T> | undefined) {
    if (entry) this.entries.set(id, entry);
    else if (!this.entries.delete(id)) return;
    this.watchers.get(id)?.forEach((listener) => listener());
    this.observers.forEach((listener) => listener());
  }

  watch(id: string, listener: () => void) {
    const listeners = this.watchers.get(id) ?? new Set();
    this.watchers.set(id, listeners.add(listener));
    return () => {
      listeners.delete(listener);
      if (listeners.size === 0 && this.watchers.get(id) === listeners) this.watchers.delete(id);
    };
  }

  /** Whether an editor for this draft is on screen. */
  watched(id: string) {
    return this.watchers.has(id);
  }

  observe(listener: () => void) {
    this.observers.add(listener);
    return () => void this.observers.delete(listener);
  }

  hasUnsaved() {
    return [...this.entries.values()].some((entry) => entry.unsaved);
  }

  forget(project: string) {
    for (const id of [...this.entries.keys()]) {
      if ((JSON.parse(id) as DraftKey)[1] === project) this.set(id, undefined);
    }
  }
}

const stores = new WeakMap<QueryClient, DraftStore>();

function draftStore(client: QueryClient): DraftStore {
  let store = stores.get(client);
  if (!store) stores.set(client, (store = new DraftStore()));
  return store;
}

const draftId = (key: DraftKey) => JSON.stringify(key);

/** Record an edit; one that returns to the saved value leaves nothing to save. */
function edit<T>(store: DraftStore, id: string, saved: T, same: (a: T, b: T) => boolean, next: T) {
  const entry = store.get<T>(id);
  const base = entry ? entry.base : saved;
  const saving = entry?.saving ?? false;
  const unsaved = saving || !same(next, base);
  store.set<T>(id, { base, draft: next, previous: entry?.previous, saving, unsaved, conflict: unsaved && (entry?.conflict ?? false) });
}

export type AutosaveOptions<T> = {
  key: DraftKey;
  /** The saved value as the page currently knows it. */
  saved: T;
  /** False while `saved` is a stand-in for data still loading; a kept draft waits for it. */
  loaded?: boolean;
  /** Write the draft, update the page's data and resolve with the value now saved. */
  save: (draft: T, base: T) => Promise<T>;
  /** Names the edit in a message shown after its editor has gone. */
  label: string;
  /** Save this long after the last change (0 saves at once); null saves only on leaving. */
  pause: number | null;
  /** Writes are refused right now; the draft waits. */
  blocked?: boolean;
  same?: (a: T, b: T) => boolean;
  /** Lay the edit over a newer saved value; undefined when both changed the same thing. */
  merge?: (base: T, draft: T, latest: T) => T | undefined;
  /** Every change up to now is saved. */
  onSaved?: () => void;
};

export type Autosave<T> = {
  /** What the editor shows: the draft, else the saved value. */
  value: T;
  unsaved: boolean;
  saving: boolean;
  /** Something was saved here and nothing changed since. */
  saved: boolean;
  /** The saved value changed elsewhere; saving waits for `keep` or `discard`. */
  conflict: boolean;
  error: unknown;
  /** The draft waits for a decision: its save failed or it conflicts. */
  held: boolean;
  change: (next: T | ((current: T) => T)) => void;
  /** The person left the field: save now, unless the last attempt failed. */
  leave: () => void;
  /** Save now, retrying a failed attempt. */
  save: () => void;
  /** Replace the newer saved value with this draft. */
  keep: () => void;
  /** Drop the draft and show the saved value. */
  discard: () => void;
};

/**
 * One value that saves itself. Changes are written after a pause and on leaving; typing goes on
 * during a write and its remainder is written next, so writes of one value never overlap. The
 * draft lives in the session store until the server accepted it: a failed or conflicting save
 * keeps it for the next visit, and a write in flight finishes after the editor is gone.
 */
export function useAutosave<T>(input: AutosaveOptions<T>): Autosave<T> {
  const { t } = useI18n();
  const store = draftStore(useQueryClient());
  const { saved, loaded = true, pause, blocked = false, same = Object.is, merge } = input;
  const id = draftId(input.key);
  const entry = useSyncExternalStore(
    useCallback((listener: () => void) => store.watch(id, listener), [store, id]),
    () => store.get<T>(id),
  );
  const [finished, setFinished] = useState(false);

  const lagging = entry?.previous !== undefined && same(saved, entry.previous);
  const moved = loaded && entry !== undefined && !same(saved, entry.base) && !lagging;
  const merged = entry?.unsaved && !entry.saving && moved ? merge?.(entry.base, entry.draft, saved) : undefined;
  const conflict = Boolean(entry?.unsaved && !entry.saving && merged === undefined && (entry.conflict || moved));

  // One holder per draft, so a write that outlives the editor keeps the options it belongs to.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const latest = useMemo(() => ({ current: { ...input, same, t, conflict } }), [id]);
  latest.current = { ...input, same, t, conflict };

  const run = useCallback(async () => {
    for (let rebases = 0; ; ) {
      const entry = store.get<T>(id);
      if (!entry?.unsaved || entry.saving) return;
      const { base, draft } = entry;
      const options = latest.current;
      store.set<T>(id, { ...entry, saving: true, conflict: false, error: undefined });
      try {
        const value = await options.save(draft, base);
        const now = store.get<T>(id);
        if (!now) return;
        const done = now.draft === draft || options.same(now.draft, value);
        const watched = store.watched(id);
        store.set<T>(
          id,
          done && !watched
            ? undefined
            : { base: value, previous: base, draft: done ? value : now.draft, unsaved: !done, saving: false, conflict: false },
        );
        if (done) {
          setFinished(true);
          options.onSaved?.();
          return;
        }
        // The pause after the last keystroke saves the rest, unless nobody is typing any more.
        if (watched && options.pause !== 0) return;
        rebases = 0;
      } catch (error) {
        const now = store.get<T>(id);
        if (!now) return;
        const refused = error instanceof SaveConflict;
        if (refused && error.latest !== undefined && rebases < MAX_REBASES) {
          const newest = error.latest as T;
          const next = options.merge?.(base, now.draft, newest);
          if (next !== undefined) {
            rebases += 1;
            store.set<T>(id, { base: newest, draft: next, unsaved: true, saving: false, conflict: false });
            continue;
          }
        }
        store.set<T>(id, { ...now, saving: false, conflict: refused, error: refused ? undefined : error });
        if (!store.watched(id)) {
          const { label, t } = options;
          toast.error(
            refused
              ? t("shell.autosave.conflictAway", { label })
              : t("shell.autosave.failedAway", { label, reason: errorMessage(error, t) }),
          );
        }
        return;
      }
    }
  }, [store, id, latest]);

  const leave = useCallback(() => {
    if (!latest.current.conflict && store.get(id)?.error === undefined) void run();
  }, [store, id, latest, run]);

  // Follow the saved value: forget a finished draft once the page shows it, and lay an open one
  // over a newer value when the two do not touch the same thing.
  useEffect(() => {
    if (!entry || entry.saving || !loaded) return;
    if (!entry.unsaved) {
      if (!lagging || same(saved, entry.base)) store.set(id, undefined);
    } else if (merged !== undefined) {
      store.set<T>(id, { base: saved, draft: merged, unsaved: !same(merged, saved), saving: false, conflict: false, error: entry.error });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [entry, saved, loaded]);

  const projectBusy = isErrorEnvelope(entry?.error) && entry.error.code === "project_busy";
  const wait = entry?.error === undefined ? pause : projectBusy ? BUSY_RETRY_MS : null;
  const ready = Boolean(loaded && entry?.unsaved && !entry.saving && !conflict && merged === undefined && !blocked);
  useEffect(() => {
    if (!ready || wait === null) return;
    if (wait === 0) {
      void run();
      return;
    }
    const timer = setTimeout(() => void run(), wait);
    return () => clearTimeout(timer);
  }, [entry, ready, wait, run]);

  useEffect(() => {
    store.leaving.add(leave);
    return () => {
      store.leaving.delete(leave);
      leave();
    };
  }, [store, leave]);

  return {
    value: entry ? entry.draft : saved,
    unsaved: entry?.unsaved ?? false,
    saving: entry?.saving ?? false,
    saved: finished && !entry?.unsaved,
    conflict,
    error: entry?.error,
    held: conflict || entry?.error !== undefined,
    change(next) {
      const current = store.get<T>(id);
      const value = typeof next === "function" ? (next as (current: T) => T)(current ? current.draft : latest.current.saved) : next;
      edit(store, id, latest.current.saved, latest.current.same, value);
    },
    leave: () => {
      if (!blocked) leave();
    },
    save: () => {
      if (!blocked && !conflict) void run();
    },
    keep() {
      const current = store.get<T>(id);
      if (!current || current.saving) return;
      store.set<T>(id, { base: saved, draft: current.draft, unsaved: !same(current.draft, saved), saving: false, conflict: false });
      if (!blocked) void run();
    },
    discard() {
      if (!store.get(id)?.saving) store.set(id, undefined);
    },
  };
}

/** Put a value into a draft whose editor is not on screen yet. */
export function useStartDraft() {
  const store = draftStore(useQueryClient());
  return useCallback(
    (key: DraftKey, saved: string | null, value: string) => edit<string | null>(store, draftId(key), saved, Object.is, value),
    [store],
  );
}

/** Whether this draft failed to save or conflicts, so its place can point to it. */
export function useHeldDraft(key: DraftKey): boolean {
  const store = draftStore(useQueryClient());
  const id = draftId(key);
  return useSyncExternalStore(
    useCallback((listener: () => void) => store.observe(listener), [store]),
    () => {
      const entry = store.get(id);
      return Boolean(entry?.unsaved && !entry.saving && (entry.conflict || entry.error !== undefined));
    },
  );
}

/** Whether any edit of this session is not saved yet. */
export function useUnsavedDrafts(): boolean {
  const store = draftStore(useQueryClient());
  return useSyncExternalStore(
    useCallback((listener: () => void) => store.observe(listener), [store]),
    () => store.hasUnsaved(),
  );
}

/** Closing or reloading the window saves open edits and asks first while any is unsaved. */
export function useUnsavedGuard() {
  const store = draftStore(useQueryClient());
  useEffect(() => {
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      store.leaving.forEach((save) => save());
      if (store.hasUnsaved()) event.preventDefault();
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [store]);
}

/** Drop a deleted project's drafts. */
export function forgetDrafts(client: QueryClient, project: string) {
  draftStore(client).forget(project);
}
