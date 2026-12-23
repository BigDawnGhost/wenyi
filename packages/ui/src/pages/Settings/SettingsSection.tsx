import { useId, type ReactNode } from "react";
import "./SettingsSection.css";

/**
 * Settings layout shared by the global settings page, the project configuration page and
 * host-owned sections (`@wenyi/ui/settings`). A section is one card; rows put the label and
 * description on the left and a single control on the right.
 */
export function SettingsSection({
  title,
  meta,
  actions,
  id,
  children,
  "data-testid": testId,
}: {
  title: ReactNode;
  /** Quiet note beside the title, such as where the setting applies. */
  meta?: ReactNode;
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
        {meta || actions ? (
          <div className="cluster settings-section__aside">
            {meta ? <span className="card__meta">{meta}</span> : null}
            {actions}
          </div>
        ) : null}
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

/** Subheading that splits a long section into groups. */
export function SettingsGroupHeader({ children, actions }: { children: ReactNode; actions?: ReactNode }) {
  return (
    <div className="settings-group-header spread">
      <h3 className="settings-group-header__title">{children}</h3>
      {actions ? <div className="cluster">{actions}</div> : null}
    </div>
  );
}

/** Class for a control sitting on the right of a settings row. */
export const SETTINGS_CONTROL_CLASSNAME = "settings-row__control";
