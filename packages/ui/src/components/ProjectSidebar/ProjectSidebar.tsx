import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, isProjectBusy } from "../../api";
import { useI18n } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import type { Project } from "../../model/types";
import {
  reconcileActiveProject,
  selectableProjectIds,
  setActiveProjectId,
  useActiveProjectId,
} from "../../hooks/useActiveProject";
import { useAsync } from "../../hooks/useAsync";
import { useWorkflow } from "../../hooks/useWorkflow";
import { ProjectMenu, type ProjectActionKind } from "../ProjectMenu/ProjectMenu";
import { statusTone, type StatusTone } from "../StatusBadge/StatusBadge";
import { UiIcon } from "../UiIcon/UiIcon";
import "./ProjectSidebar.css";

export type { ProjectActionKind };

/** The list refreshes on this cadence while any project has an active run. */
const BUSY_REFRESH_MS = 5000;

/** Query key of the project list shared by the sidebar, the sheet and every write that changes it. */
const projectsKey = ["projects"] as const;

/** Book-mark tone of one row; the active project follows its live workflow. */
export function rowTone(project: Project, liveBusy: boolean): StatusTone {
  const tone = statusTone(project.status, project.error ?? null);
  return liveBusy && tone !== "error" ? "active" : tone;
}

/**
 * Left sidebar listing the projects. Rows show the book mark (tinted by status, like the
 * project-bar key), the name and the language pair, plus a ⋯ menu with export / configuration /
 * delete. A dashed create-project row trails the list; the foot carries the global settings key (the
 * settings sidebar takes this sidebar's place while settings are open).
 * A project whose folder is unavailable stays listed but cannot be opened.
 */
export function ProjectSidebar({
  onProjectAction,
  onCreateProject,
  onOpenSettings,
}: {
  onProjectAction: (project: Project, kind: ProjectActionKind) => void;
  onCreateProject: () => void;
  onOpenSettings: () => void;
}) {
  const { t } = useI18n();
  const activeId = useActiveProjectId();
  // The cached list decides the cadence; this render re-runs whenever that list changes.
  const anyBusy = useQueryClient().getQueryData<Project[]>(projectsKey)?.some((p) => isProjectBusy(p.status)) ?? false;
  const { data, loading, error, reload } = useAsync<Project[]>(projectsKey, () => api.listProjects(), {
    refetchInterval: anyBusy ? BUSY_REFRESH_MS : false,
  });
  const projects = data ?? [];
  const activeBusy = useWorkflow(activeId).busy;

  // Keep the selection on a project that exists: the remembered one, else the first listed.
  useEffect(() => {
    if (data) reconcileActiveProject(selectableProjectIds(data));
  }, [data]);

  return (
    <aside className="project-sidebar" aria-label={t("shell.sidebar.label")}>
      <div className="project-sidebar__head">
        <span className="project-sidebar__title">{t("shell.sidebar.title")}</span>
        <span className="project-sidebar__count text-caption text-faint text-tabular">{projects.length}</span>
      </div>
      <nav className="project-sidebar__nav" aria-label={t("shell.sidebar.nav")}>
        {loading && !data ? (
          <p className="project-sidebar__status text-caption text-muted" role="status">{t("shell.sidebar.loading")}</p>
        ) : error && !data ? (
          <div className="project-sidebar__status text-caption" role="alert">
            <span>{errorMessage(error, t)}</span>
            <button type="button" className="link" onClick={reload}>{t("common.retry")}</button>
          </div>
        ) : projects.length === 0 ? (
          <p className="project-sidebar__status text-caption text-muted">{t("shell.sidebar.empty")}</p>
        ) : (
          <ul className="project-sidebar__list">
            {projects.map((project) => {
              const unavailable = project.available === false;
              const active = project.id === activeId;
              const selected = active;
              const tone = rowTone(project, active && activeBusy);
              const languages = `${(project.source_lang ?? "—").toUpperCase()} → ${(project.target_lang ?? "—").toUpperCase()}`;
              return (
                <li
                  key={project.id}
                  className="project-sidebar__row"
                  data-active={selected ? "true" : undefined}
                  data-unavailable={unavailable ? "true" : undefined}
                >
                  <button
                    type="button"
                    className="project-sidebar__item"
                    aria-current={selected ? "true" : undefined}
                    aria-disabled={unavailable || undefined}
                    data-project-id={project.id}
                    title={unavailable ? t("dashboard.projectUnavailable") : project.error ?? project.name}
                    onClick={() => {
                      if (unavailable) return;
                      setActiveProjectId(project.id);
                    }}
                  >
                    <span className="project-sidebar__icon" data-tone={tone} aria-hidden="true"><UiIcon name="book" className="icon--sm" /></span>
                    <span className="project-sidebar__main">
                      <span className="project-sidebar__name">{project.name}</span>
                      <span className="project-sidebar__meta text-caption text-muted">
                        {unavailable ? t("dashboard.projectUnavailable") : languages}
                      </span>
                    </span>
                  </button>
                  <ProjectMenu projectName={project.name} onAction={(kind) => onProjectAction(project, kind)} />
                </li>
              );
            })}
          </ul>
        )}
        <button type="button" id="create-project-trigger" className="project-sidebar__create" onClick={onCreateProject}>
          <span className="project-sidebar__create-icon" aria-hidden="true"><UiIcon name="plus" className="icon--sm" /></span>
          <span>{t("common.createProject")}</span>
        </button>
      </nav>
      <div className="project-sidebar__foot">
        <button
          type="button"
          className="project-sidebar__settings"
          onClick={onOpenSettings}
        >
          <UiIcon name="settings" className="icon--sm" />
          <span>{t("shell.sidebar.settings")}</span>
        </button>
      </div>
    </aside>
  );
}
