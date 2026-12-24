import { useEffect, useId, useRef, useState, type FocusEvent } from "react";
import { useI18n, type MessageKey } from "../../i18n";
import type { PhaseId, PhaseState, Workflow, WorkflowPhase } from "../../model/types";
import { PHASE_ORDER, phasePercent, workflowPercent } from "../../model/workflowPhases";
import { useHoverIntent } from "../../hooks/useHoverIntent";
import { useTaskControl } from "../../hooks/useWorkflow";
import { Button } from "../Button/Button";
import { projectStatusText, statusTone, type StatusTone } from "../StatusBadge/StatusBadge";
import { UiIcon, type IconName } from "../UiIcon/UiIcon";
import "./ProjectStatusButton.css";

const PHASE_LABEL: Record<PhaseId, MessageKey> = {
  preparation: "shell.phase.preparation",
  translation: "shell.phase.translation",
  review: "shell.phase.review",
};
const STATE_TEXT: Record<PhaseState, MessageKey> = {
  pending: "shell.phaseState.pending",
  running: "shell.phaseState.running",
  done: "shell.phaseState.done",
  paused: "shell.phaseState.paused",
  failed: "shell.phaseState.failed",
  off: "shell.phaseState.off",
};
const TONE_ICON: Record<StatusTone, IconName> = { error: "alert", warning: "pause", done: "check", active: "spinner", idle: "clock" };

function focusVisible(element: Element): boolean {
  try {
    return element.matches(":focus-visible");
  } catch {
    return true;
  }
}

/**
 * Project status key in the project bar: a tonal rounded key. Hovering, keyboard focus or a click
 * opens a rounded panel straight below with the status, overall progress, the three phase rows,
 * the recorded error and the one task action the project offers (start, pause or resume).
 * Escape or a press outside closes it; a click pins it open.
 */
export function ProjectStatusButton({
  projectId,
  status,
  workflow,
  runBusy = false,
  problem = null,
}: {
  projectId: string;
  /** Saved project status (`/projects/{pid}`). */
  status: string;
  workflow: Workflow | null;
  /** The live workflow reports an active run. */
  runBusy?: boolean;
  problem?: string | null;
}) {
  const { t } = useI18n();
  // Shared with the overview's floating key: one control, one in-flight guard.
  const task = useTaskControl(projectId);
  const { hovered, onMouseEnter, onMouseLeave, closeNow } = useHoverIntent();
  const [focused, setFocused] = useState(false);
  const [pinned, setPinned] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);
  const keyRef = useRef<HTMLButtonElement>(null);
  const tipId = useId();
  const open = hovered || focused || pinned;

  const baseTone = statusTone(status, problem);
  const tone: StatusTone = baseTone === "idle" && runBusy ? "active" : baseTone;
  const label = projectStatusText(status, t);
  const phases = workflow?.phases ?? [];
  const percent = workflow && phases.length > 0 ? workflowPercent(workflow) : null;
  const stageText = workflow?.stage ?? null;

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      const inside = wrapRef.current?.contains(document.activeElement) ?? false;
      closeNow();
      setFocused(false);
      setPinned(false);
      if (inside) keyRef.current?.focus();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, closeNow]);

  // A click pins the panel open; pointer presses outside the key and panel release the pin.
  useEffect(() => {
    if (!pinned) return;
    const onDown = (event: PointerEvent) => {
      if (!wrapRef.current?.contains(event.target as Node)) setPinned(false);
    };
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
  }, [pinned]);

  // Keyboard focus on the key opens the panel; focus moving into the panel keeps it open.
  const onFocus = (event: FocusEvent<HTMLDivElement>) => {
    const target = event.target as Element;
    if (target !== keyRef.current || focusVisible(target)) setFocused(true);
  };
  const onBlur = (event: FocusEvent<HTMLDivElement>) => {
    if (!wrapRef.current?.contains(event.relatedTarget as Node | null)) setFocused(false);
  };

  return (
    <div
      ref={wrapRef}
      className="project-status"
      data-tone={tone}
      data-open={open ? "true" : undefined}
      onMouseEnter={onMouseEnter}
      onMouseLeave={onMouseLeave}
      onFocus={onFocus}
      onBlur={onBlur}
    >
      <button
        ref={keyRef}
        type="button"
        className="project-status__button"
        aria-label={t(problem ? "shell.statusKey.labelWithError" : "shell.statusKey.label", { status: label })}
        aria-expanded={open}
        aria-controls={open ? tipId : undefined}
        onClick={() => setPinned((value) => !value)}
      >
        <UiIcon name={TONE_ICON[tone]} className={`project-status__icon${tone === "active" ? " project-status__spin" : ""}`} />
        <UiIcon name="chevron-down" className="project-status__caret" />
      </button>
      {open ? (
        <div className="project-status__tip" id={tipId} role="group" aria-label={t("shell.statusKey.details")}>
          <div className="project-status__tip-head">
            <span className="project-status__tip-label">{label}</span>
            {percent !== null ? (
              <span className="project-status__tip-percent text-tabular">{t("shell.statusKey.overall", { percent })}</span>
            ) : null}
          </div>
          {stageText ? <p className="project-status__stage">{stageText}</p> : null}
          {workflow ? (
            <ul className="project-status__phases" aria-label={t("shell.statusKey.phases")}>
              {PHASE_ORDER.map((id) => {
                const phase: WorkflowPhase = phases.find((p) => p.id === id) ?? { id, state: "pending" };
                return (
                  <li key={id} data-state={phase.state}>
                    <span>{t(PHASE_LABEL[id])}</span>
                    <span className="text-tabular">
                      {id === "translation" && phase.total
                        ? t("shell.phase.count", { done: phase.done ?? 0, total: phase.total, percent: phasePercent(phase) })
                        : t(STATE_TEXT[phase.state])}
                    </span>
                  </li>
                );
              })}
            </ul>
          ) : null}
          {problem ? (
            <p className="project-status__error" role="alert">
              <UiIcon name="alert" className="icon--sm" />
              <span>{problem}</span>
            </p>
          ) : null}
          {task.action ? (
            <div className="project-status__actions">
              <Button
                variant={task.action === "pause" ? "outline" : "primary"}
                size="sm"
                busy={task.pending}
                icon={<UiIcon name={task.action === "pause" ? "pause" : "play"} className="icon--sm" />}
                onClick={task.run}
              >
                {task.label}
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
