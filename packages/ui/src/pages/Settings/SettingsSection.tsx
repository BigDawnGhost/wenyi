import { useId, type ReactNode } from "react";
import "./SettingsSection.css";

/**
 * Settings layout shared by the global settings page and host-owned sections
 * (`@wenyi/ui/settings`). A section is one card; every group of settings is its own card, and
 * rows put the label and description on the left and the controls on the right. The page shows
 * the first card of a section without its head, because the page heading already names it.
 */
export function SettingsSection({
  title,
  actions,
  id,
  children,
  "data-testid": testId,
}: {
  title: ReactNode;
  /** Small keys beside the title; not for the first card of a section, whose head is hidden. */
  actions?: ReactNode;
  id?: string;
  children: ReactNode;
  "data-testid"?: string;
}) {
  const fallbackId = useId();
  const titleId = id ? `${id}-title` : fallbackId;
  return (
    <section className="card ov-usage settings-section" id={id} data-testid={testId} aria-labelledby={titleId}>
      <div className="ov-usage__head">
        <h2 className="card__title" id={titleId}>{title}</h2>
        {actions ? <div className="cluster">{actions}</div> : null}
      </div>
      <div className="ov-usage__body">{children}</div>
    </section>
  );
}

/** Vertical stack of rows with hairlines between siblings. */
export function SettingsRows({ children }: { children: ReactNode }) {
  return <div className="settings-rows">{children}</div>;
}

/** One setting: label and optional description on the left, the control on the right. */
export function SettingsRow({
  label,
  description,
  htmlFor,
  children,
}: {
  label: ReactNode;
  description?: ReactNode;
  /** Id of the control, so the visible label names it. */
  htmlFor?: string;
  children: ReactNode;
}) {
  return (
    <div className="settings-row">
      <div className="settings-row__text">
        {htmlFor ? (
          <label className="settings-row__label" htmlFor={htmlFor}>{label}</label>
        ) : (
          <span className="settings-row__label">{label}</span>
        )}
        {description ? <span className="settings-row__desc">{description}</span> : null}
      </div>
      {children}
    </div>
  );
}

/** Small keys on the right of a row, kept together when the row wraps. */
export function SettingsActions({ children }: { children: ReactNode }) {
  return <div className="cluster settings-row__actions">{children}</div>;
}

/** Full-width content under a row's label and control: progress, a confirmation or a failure. */
export function SettingsRowDetail({ children }: { children: ReactNode }) {
  return <div className="settings-row__detail">{children}</div>;
}

/** Class for a control sitting on the right of a settings row. */
export const SETTINGS_CONTROL_CLASSNAME = "settings-row__control";
