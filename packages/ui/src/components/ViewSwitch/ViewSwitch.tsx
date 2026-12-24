import { useI18n, type MessageKey } from "../../i18n";
import type { ViewName } from "../../hooks/useRoute";
import "./ViewSwitch.css";

/** Project views in tab order; settings is reached from the sidebar foot, not from here. */
const VIEWS: { id: ViewName; label: MessageKey }[] = [
  { id: "overview", label: "shell.view.overview" },
  { id: "workbench", label: "shell.view.workbench" },
  { id: "library", label: "shell.view.library" },
  { id: "export", label: "shell.view.export" },
  { id: "events", label: "shell.view.events" },
  { id: "config", label: "shell.view.config" },
];

/** Top-level view switch in the project bar: six tabs, keyboard arrows move between them. When
 *  the settings page is open no tab is active, but the roving tab stop stays on the first tab. */
export function ViewSwitch({ value, onChange }: { value: ViewName; onChange: (view: ViewName) => void }) {
  const { t } = useI18n();
  const activeIndex = VIEWS.findIndex((view) => view.id === value);
  const focusableIndex = activeIndex >= 0 ? activeIndex : 0;

  // Arrow keys select the neighbouring tab and keep keyboard focus on the tab they selected.
  const move = (tablist: HTMLElement, direction: 1 | -1) => {
    const base = activeIndex >= 0 ? activeIndex : direction > 0 ? -1 : 0;
    const next = VIEWS[(base + direction + VIEWS.length) % VIEWS.length];
    onChange(next.id);
    tablist.querySelector<HTMLButtonElement>(`[data-view="${next.id}"]`)?.focus();
  };

  return (
    <div
      className="view-switch"
      role="tablist"
      aria-label={t("shell.view.label")}
      onKeyDown={(event) => {
        if (event.key === "ArrowRight") {
          event.preventDefault();
          move(event.currentTarget, 1);
        } else if (event.key === "ArrowLeft") {
          event.preventDefault();
          move(event.currentTarget, -1);
        }
      }}
    >
      {VIEWS.map((view, index) => {
        const active = view.id === value;
        return (
          <button
            key={view.id}
            type="button"
            role="tab"
            className={`view-switch__tab bevel${active ? " is-active" : ""}`}
            aria-selected={active}
            tabIndex={index === focusableIndex ? 0 : -1}
            data-view={view.id}
            onClick={() => onChange(view.id)}
          >
            {t(view.label)}
          </button>
        );
      })}
    </div>
  );
}
