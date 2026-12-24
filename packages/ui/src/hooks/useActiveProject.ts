import { useSyncExternalStore } from "react";
import { platform } from "../platform";

/**
 * Active project id shared by the sidebar and every page. The selection is remembered in the
 * host's preferences so the next launch reopens the same project; `reconcileActiveProject`
 * replaces a remembered id that no longer exists once the project list has loaded.
 */
const STORAGE_KEY = "wenyi.lastProject";
let activeProjectId: string | undefined;
const listeners = new Set<() => void>();

function read(): string {
  if (activeProjectId === undefined) {
    try {
      activeProjectId = platform().preferences.get(STORAGE_KEY) ?? "";
    } catch {
      activeProjectId = "";
    }
  }
  return activeProjectId;
}

/** The selected project id, or "" while no project is selected. */
export function getActiveProjectId(): string {
  return read();
}

export function setActiveProjectId(id: string) {
  if (id === read()) return;
  activeProjectId = id;
  try {
    if (id) platform().preferences.set(STORAGE_KEY, id);
  } catch {
    /* The selection still holds for this session. */
  }
  for (const listener of listeners) listener();
}

/** Ids the selection may settle on: listed projects whose folder is reachable. */
export function selectableProjectIds(projects: readonly { id: string; available?: boolean }[]): string[] {
  return projects.filter((project) => project.available !== false).map((project) => project.id);
}

/** Keep the selection on an existing project: the remembered one, else the first listed. */
export function reconcileActiveProject(ids: readonly string[]) {
  const current = read();
  if (current && ids.includes(current)) return;
  setActiveProjectId(ids[0] ?? "");
}

export function subscribeActiveProject(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Returns the active project id ("" when none) and re-renders when the selection changes. */
export function useActiveProjectId(): string {
  return useSyncExternalStore(subscribeActiveProject, getActiveProjectId, getActiveProjectId);
}
