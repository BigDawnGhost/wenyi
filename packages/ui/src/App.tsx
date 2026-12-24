import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { AppTitlebar } from "./components/AppTitlebar/AppTitlebar";
import { NoProjectView } from "./components/NoProjectView/NoProjectView";
import { ProjectActionModals, type ProjectActionRequest } from "./components/ProjectActionModals/ProjectActionModals";
import { ProjectBar } from "./components/ProjectBar/ProjectBar";
import { ProjectSidebar, type ProjectActionKind } from "./components/ProjectSidebar/ProjectSidebar";
import { availableSettingsSections, resolveSettingsSection } from "./components/SettingsSidebar/sections";
import { SettingsSidebar } from "./components/SettingsSidebar/SettingsSidebar";
import { SheetErrorBoundary } from "./components/SheetErrorBoundary/SheetErrorBoundary";
import { ToastHost } from "./components/Toast/Toast";
import { setActiveProjectId, useActiveProjectId } from "./hooks/useActiveProject";
import { useAsync } from "./hooks/useAsync";
import { useUnsavedGuard } from "./hooks/useAutosave";
import { useDocumentTitle } from "./hooks/useDocumentTitle";
import { ProgressSubscription } from "./hooks/useProgress";
import { useRoute, type Route } from "./hooks/useRoute";
import { revealThemeShell } from "./hooks/useTheme";
import { useI18n } from "./i18n";
import type { Project, ProjectDetail } from "./model/types";
import { OverviewView } from "./pages/Overview/OverviewView";

// The landing view ships with the shell; the others load on first visit so no chunk grows past
// the bundle budget. A failed chunk load surfaces through SheetErrorBoundary like any render error.
const ConfigView = lazy(() => import("./pages/Config/ConfigView").then((m) => ({ default: m.ConfigView })));
const EventsView = lazy(() => import("./pages/Events/EventsView").then((m) => ({ default: m.EventsView })));
const ExportView = lazy(() => import("./pages/Export/ExportView").then((m) => ({ default: m.ExportView })));
const LibraryView = lazy(() => import("./pages/Library/LibraryView").then((m) => ({ default: m.LibraryView })));
const SettingsView = lazy(() => import("./pages/Settings/SettingsView").then((m) => ({ default: m.SettingsView })));
const WorkbenchView = lazy(() => import("./pages/Workbench/WorkbenchView").then((m) => ({ default: m.WorkbenchView })));
const viewFallback = <div className="view" aria-busy="true" />;

/**
 * Root: registers the titlebar, the left sidebar (projects, or the settings sections while the
 * global settings are open) and the single right-hand sheet (project bar + one of the six project
 * views, or one settings section). Only the active view is mounted,
 * keyed by project so switching projects starts each view fresh. The create and delete dialogs
 * sit beside the sheet. Styles come from the host's `@wenyi/ui/styles.css` import.
 */
function App() {
  const { route, navigate } = useRoute();
  const projectId = useActiveProjectId();
  const projects = useAsync<Project[]>(["projects"], () => api.listProjects());
  const [action, setAction] = useState<ProjectActionRequest>(null);
  const settings = route.name === "settings";
  const { t, locale } = useI18n();
  const settingsSections = availableSettingsSections(t, locale);
  const settingsSection = resolveSettingsSection(route.section, settingsSections);
  // Where the settings sidebar's Back key returns: the last project view that was open.
  const projectRoute = useRef<Route>({ name: "overview" });
  useEffect(() => {
    if (route.name !== "settings") projectRoute.current = route;
  }, [route]);
  useUnsavedGuard();
  useDocumentTitle(route.name, projects.data?.find((project) => project.id === projectId)?.name);

  // Drop the transparent boot canvas once the shell has painted (next frame after commit).
  useEffect(() => {
    const frame = requestAnimationFrame(() => revealThemeShell());
    return () => cancelAnimationFrame(frame);
  }, []);

  // A chapter index belongs to one project; switching projects returns the workbench to its start.
  const previousProject = useRef(projectId);
  useEffect(() => {
    if (previousProject.current === projectId) return;
    previousProject.current = projectId;
    if (route.name === "workbench" && route.chapter !== undefined) navigate({ name: "workbench" });
  }, [projectId, route.name, route.chapter, navigate]);

  const openProjectAction = (project: Project, kind: ProjectActionKind) => {
    if (kind === "delete") return setAction({ kind: "delete", project });
    setActiveProjectId(project.id);
    navigate({ name: kind });
  };
  const openCreatedProject = (project: ProjectDetail) => {
    setAction(null);
    setActiveProjectId(project.id);
    navigate({ name: "overview" });
  };

  return (
    <>
      <AppTitlebar />
      <div className="app-shell">
        {settings ? (
          <SettingsSidebar
            sections={settingsSections}
            active={settingsSection}
            onBack={() => navigate(projectRoute.current)}
          />
        ) : (
          <ProjectSidebar
            onProjectAction={openProjectAction}
            onCreateProject={() => setAction({ kind: "create" })}
            onOpenSettings={() => navigate({ name: "settings" })}
          />
        )}
        <main className="project-sheet">
          <SheetErrorBoundary resetKey={`${route.name}:${projectId}`}>
            {settings ? (
              <Suspense fallback={viewFallback}>
                <SettingsView section={settingsSection} />
              </Suspense>
            ) : !projectId ? (
              projects.data ? <NoProjectView onCreateProject={() => setAction({ kind: "create" })} /> : null
            ) : (
              <>
                <ProjectBar projectId={projectId} view={route.name} onViewChange={(name) => navigate({ name })} />
                {/* Only the view waits for its chunk: the project bar (and the focused tab) stays put. */}
                <Suspense fallback={viewFallback}>
                {route.name === "workbench" ? (
                  <WorkbenchView
                    key={projectId}
                    chapterIndex={route.chapter}
                    onSelectChapter={(chapter) => navigate({ name: "workbench", chapter })}
                  />
                ) : route.name === "library" ? (
                  <LibraryView
                    key={projectId}
                    tab={route.tab}
                    onTabChange={(tab) => navigate({ name: "library", tab })}
                    onGoChapter={(chapter) => navigate({ name: "workbench", chapter })}
                  />
                ) : route.name === "export" ? (
                  <ExportView key={projectId} />
                ) : route.name === "events" ? (
                  <EventsView key={projectId} />
                ) : route.name === "config" ? (
                  <ConfigView key={projectId} />
                ) : (
                  <OverviewView key={projectId} />
                )}
                </Suspense>
              </>
            )}
          </SheetErrorBoundary>
        </main>
      </div>
      {/* The one live-progress socket and run polling, for the selected project only. */}
      {projectId ? <ProgressSubscription key={projectId} projectId={projectId} /> : null}
      <ProjectActionModals request={action} onClose={() => setAction(null)} onCreated={openCreatedProject} />
      <ToastHost />
    </>
  );
}

export default App;
