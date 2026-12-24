import { useSyncExternalStore } from "react";
import { platform } from "../platform";

export type ThemePreference = "light" | "dark" | "system";

/** Host preference key; the hosts' index.html boot script reads the same key before first paint. */
export const THEME_STORAGE_KEY = "wenyi.theme";
/** Native window backdrop per resolved theme; matches `--background` (oklch 0.9795 / 0.1999). */
const WINDOW_BACKDROPS = { light: "#f8f8f8", dark: "#161616" } as const;
const listeners = new Set<() => void>();
const media =
  typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia("(prefers-color-scheme: dark)")
    : null;

export function isThemePreference(value: unknown): value is ThemePreference {
  return value === "light" || value === "dark" || value === "system";
}

function readStored(): ThemePreference {
  try {
    const raw = platform().preferences.get(THEME_STORAGE_KEY);
    return isThemePreference(raw) ? raw : "light";
  } catch {
    return "light";
  }
}

let preference: ThemePreference | undefined;
const current = () => (preference ??= readStored());

/** The theme class actually worn by <html>: explicit preference, or the system colour scheme. */
export function resolvedTheme(target: ThemePreference = current()): "light" | "dark" {
  if (target === "system") return media?.matches ? "dark" : "light";
  return target;
}

function isBooting(): boolean {
  return typeof document !== "undefined" && document.documentElement.classList.contains("booting");
}

/** Keeps a native window backdrop on the same tone, so resize-exposed edges never flash white. */
function syncWindowBackdrop(resolved: "light" | "dark") {
  // While booting the document is transparent on purpose so a native window material shows;
  // painting an opaque backdrop here would hide it before the shell is revealed.
  if (isBooting()) return;
  const window = platform().capabilities.window;
  if (!window) return;
  void window.setBackgroundColor(WINDOW_BACKDROPS[resolved]).catch(() => {});
}

/** Called after React has painted the shell: drops the transparent boot canvas and syncs the backdrop. */
export function revealThemeShell() {
  if (typeof document === "undefined") return;
  document.documentElement.classList.remove("booting");
  syncWindowBackdrop(resolvedTheme());
}

function applyTheme() {
  if (typeof document === "undefined") return;
  const resolved = resolvedTheme();
  document.documentElement.classList.toggle("dark", resolved === "dark");
  document.documentElement.style.colorScheme = resolved;
  syncWindowBackdrop(resolved);
}

/** Applies the stored preference and follows system changes while "system" is selected. */
export function initTheme() {
  applyTheme();
  media?.addEventListener("change", () => {
    if (current() === "system") {
      applyTheme();
      for (const listener of listeners) listener();
    }
  });
}

export function getThemePreference(): ThemePreference {
  return current();
}

export function setThemePreference(next: ThemePreference) {
  preference = next;
  try {
    platform().preferences.set(THEME_STORAGE_KEY, next);
  } catch {
    /* Storage unavailable: the preference still applies for this session. */
  }
  applyTheme();
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Current theme preference; switching applies immediately through the `.dark` token layer. */
export function useTheme(): ThemePreference {
  return useSyncExternalStore(subscribe, getThemePreference, () => "light" as ThemePreference);
}
