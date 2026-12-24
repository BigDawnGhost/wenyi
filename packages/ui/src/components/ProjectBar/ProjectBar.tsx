import { api, isProjectBusy } from "../../api";
import { useI18n } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import type { ProjectDetail } from "../../model/types";
import { PHASE_ORDER, phasePercent, workflowPercent } from "../../model/workflowPhases";
import { useAsync } from "../../hooks/useAsync";
import type { ViewName } from "../../hooks/useRoute";
import { useWorkflow } from "../../hooks/useWorkflow";
import { ProjectStatusButton } from "../ProjectStatusButton/ProjectStatusButton";
import { ViewSwitch } from "../ViewSwitch/ViewSwitch";
import "./ProjectBar.css";

/**
 * Project bar pinned to the top of the sheet: identity row (name, language pair, status key) on
 * the left and the view switch on the right. The bottom edge carries the three-phase workflow
 * progress in place of a border; the status key opens the phase details, any recorded error and
 * the task action.
 */
export function ProjectBar({
  projectId,
  view,
  onViewChange,
}: {
  projectId: string;
  view: ViewName;
  onViewChange: (view: ViewName) => void;
}) {
  const { t } = useI18n();
  const workflowState = useWorkflow(projectId);
  // Polling while a run is active belongs to the app's single ProgressSubscription.
  const projectState = useAsync<ProjectDetail>(["project", projectId], () => api.getProject(projectId), {
    enabled: Boolean(projectId),
  });
  const project = projectState.data;
  const workflow = workflowState.data ?? null;
  const running = workflowState.busy || isProjectBusy(project?.status);
  const source = (project?.source_lang ?? "").toUpperCase();
  const target = (project?.target_lang ?? "").toUpperCase();
  const readFailure = projectState.error ?? workflowState.error;
  const problem = readFailure ? errorMessage(readFailure, t) : workflow?.error || project?.error || null;

  return (
    <header className="project-bar">
      <div className="project-bar__main">
        <div className="project-bar__row">
          <h1>{project?.name ?? (projectState.loading ? t("shell.bar.loading") : t("shell.bar.project"))}</h1>
          {source || target ? <span className="project-bar__lang">{[source || "—", target || "—"].join(" → ")}</span> : null}
          {project || problem ? (
            <ProjectStatusButton
              key={projectId}
              projectId={projectId}
              status={project?.status ?? (problem ? "error" : "")}
              workflow={workflow}
              runBusy={workflowState.busy}
              problem={problem}
            />
          ) : null}
        </div>
      </div>
      <ViewSwitch value={view} onChange={onViewChange} />
      <div
        className="project-bar__progress"
        role="progressbar"
        aria-label={t("shell.bar.progress")}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={workflow ? workflowPercent(workflow) : 0}
      >
        {PHASE_ORDER.map((id) => {
          const phase = workflow?.phases.find((p) => p.id === id);
          const pct = phase ? phasePercent(phase) : 0;
          // Without phase detail yet, an active run still shows the sweep on every segment.
          const state = phase?.state ?? (running ? "running" : "pending");
          return (
            <span key={id} className="project-bar__segment" data-state={state} aria-hidden="true">
              <i style={{ width: `${pct}%` }} />
            </span>
          );
        })}
      </div>
    </header>
  );
}
