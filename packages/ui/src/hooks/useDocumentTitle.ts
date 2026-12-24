import { useEffect } from "react";
import { useI18n, type MessageKey } from "../i18n";
import type { ViewName } from "./useRoute";

/** Window title per view; message keys so a language switch retitles the window. */
const VIEW_TITLES: Record<ViewName, MessageKey> = {
  overview: "shell.title.overview",
  workbench: "shell.title.workbench",
  library: "shell.title.library",
  export: "shell.title.export",
  events: "shell.title.events",
  config: "shell.title.config",
  settings: "shell.title.settings",
};

/** Pure title builder: the view, then the project when one belongs to the page. */
export function documentTitle(
  view: ViewName,
  projectName: string | null | undefined,
  t: (key: MessageKey, values?: Record<string, unknown>) => string,
): string {
  const title = t(VIEW_TITLES[view]);
  return projectName && view !== "settings"
    ? t("shell.documentTitleProject", { view: title, project: projectName })
    : t("shell.documentTitle", { view: title });
}

/** Keeps the window title on the active view and project name, in the interface language. */
export function useDocumentTitle(view: ViewName, projectName: string | null | undefined) {
  const { t } = useI18n();
  useEffect(() => {
    document.title = documentTitle(view, projectName, t);
  }, [view, projectName, t]);
}
