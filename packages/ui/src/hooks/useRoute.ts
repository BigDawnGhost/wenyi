import { useCallback, useEffect, useState } from "react";

/** Top-level views of the All-in-One project sheet; `settings` is the global page off the sidebar foot. */
export type ViewName = "overview" | "workbench" | "library" | "export" | "events" | "config" | "settings";

/** Library tabs addressable through #/library/:tab. */
export type LibraryTab = "terms" | "style" | "summary";

/**
 * Global settings sections addressable through #/settings/:section. `diagnostics` and `updates`
 * exist only on hosts that supply those sections; the shell falls back to `general` elsewhere.
 */
export type SettingsSectionId =
  | "general" | "providers" | "defaults" | "workflow" | "pdf" | "advanced" | "diagnostics" | "updates";
export const SETTINGS_SECTIONS: readonly SettingsSectionId[] = [
  "general", "providers", "defaults", "workflow", "pdf", "advanced", "diagnostics", "updates",
];
/** Older section links that now live inside another section. */
const SETTINGS_ALIASES: Record<string, SettingsSectionId> = { mineru: "pdf", plugins: "pdf" };

function settingsSection(param: string | undefined): SettingsSectionId {
  if (!param) return "general";
  const section = SETTINGS_ALIASES[param] ?? param;
  return SETTINGS_SECTIONS.includes(section as SettingsSectionId) ? (section as SettingsSectionId) : "general";
}

export interface Route {
  name: ViewName;
  /** Chapter index for #/workbench/:ci. */
  chapter?: number;
  /** Library tab for #/library/:tab. */
  tab?: LibraryTab;
  /** Settings section for #/settings/:section; absent means `general`. */
  section?: SettingsSectionId;
}

const VIEWS: ViewName[] = ["overview", "workbench", "library", "export", "events", "config", "settings"];
const LIBRARY_TABS: LibraryTab[] = ["terms", "style", "summary"];

/** The old synopsis and digests tabs collapsed into the single summary tab. */
const LEGACY_LIBRARY_TABS: Record<string, LibraryTab> = { synopsis: "summary", digests: "summary" };

/** Old nine-page hashes still resolve so bookmarked links keep working. */
const LEGACY: Record<string, ViewName> = {
  review: "workbench",
  proofreading: "workbench",
  contents: "workbench",
};

/** Pure parser for "#/name" or "#/name/param". */
export function parseHash(hash: string): Route {
  const raw = hash.replace(/^#/, "").replace(/^\/+/, "");
  const [name, param] = raw.split("/");
  if (name === "glossary") return { name: "library", tab: "terms" };
  if (name === "style") return { name: "library", tab: "style" };
  if (Object.hasOwn(LEGACY, name)) {
    if (name === "proofreading" && param !== undefined && /^\d+$/.test(param)) {
      return { name: "workbench", chapter: Number(param) };
    }
    return { name: LEGACY[name] };
  }
  if (!VIEWS.includes(name as ViewName)) return { name: "overview" };
  if (name === "settings") return { name: "settings", section: settingsSection(param) };
  if (name === "workbench" && param !== undefined && /^\d+$/.test(param)) {
    return { name: "workbench", chapter: Number(param) };
  }
  if (name === "library" && param !== undefined) {
    const tab = LEGACY_LIBRARY_TABS[param] ?? param;
    if (LIBRARY_TABS.includes(tab as LibraryTab)) return { name: "library", tab: tab as LibraryTab };
  }
  return { name: name as ViewName };
}

export function hashFor(route: Route): string {
  if (route.name === "workbench" && route.chapter !== undefined) return `#/workbench/${route.chapter}`;
  if (route.name === "library" && route.tab && route.tab !== "terms") return `#/library/${route.tab}`;
  if (route.name === "settings" && route.section && route.section !== "general") return `#/settings/${route.section}`;
  return `#/${route.name}`;
}

/** Minimal hash router: listens to hashchange and exposes navigate(). No dependency. */
export function useRoute() {
  const [route, setRoute] = useState<Route>(() => parseHash(window.location.hash));

  useEffect(() => {
    const onChange = () => setRoute(parseHash(window.location.hash));
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);

  const navigate = useCallback((next: Route) => {
    const target = hashFor(next);
    if (window.location.hash !== target) window.location.hash = target;
    setRoute(parseHash(target));
  }, []);

  return { route, navigate };
}
