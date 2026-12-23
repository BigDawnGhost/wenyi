import { useTaskControl } from "../../hooks/useWorkflow";
import { useI18n } from "../../i18n";
import { UiIcon } from "../UiIcon/UiIcon";
import "./ProgressTools.css";

/**
 * One floating task-control key on the right edge of the overview, matching the workbench
 * ReaderTools keys: start, pause or resume the project's task, whichever it offers now. The key
 * shows the pause glyph pressed in while a run owns the project. It stays one element across
 * roles so its hover state survives the switch, and it ignores presses while a request (or a
 * pause the backend is still carrying out) is pending.
 */
export function ProgressTools({ projectId }: { projectId: string }) {
  const { t } = useI18n();
  const task = useTaskControl(projectId);
  const running = task.action === "pause";
  const label = task.label ?? t("overview.taskUnavailable");

  return (
    <div className="progress-tools" role="toolbar" aria-orientation="vertical" aria-label={t("overview.taskControls")}>
      <button
        type="button"
        className="progress-tool bevel"
        aria-label={label}
        aria-pressed={running}
        aria-busy={task.pending || undefined}
        title={label}
        disabled={task.action === null}
        onClick={task.run}
      >
        <UiIcon name={running ? "pause" : "play"} />
      </button>
    </div>
  );
}
