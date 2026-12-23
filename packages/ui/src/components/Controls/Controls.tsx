import { forwardRef, useId, useState, type InputHTMLAttributes, type ReactNode } from "react";
import { useI18n } from "../../i18n";
import { UiIcon } from "../UiIcon/UiIcon";
import "./Controls.css";

export type CheckboxProps = Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "onChange" | "checked"> & {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  /** Visible label; omit and pass aria-label when the row already shows the text. */
  label?: ReactNode;
  /** Announce as an on/off switch instead of a checkbox. */
  asSwitch?: boolean;
};

/** Native checkbox in the shared recipe; `asSwitch` keeps the same look and announces a switch. */
export const Checkbox = forwardRef<HTMLInputElement, CheckboxProps>(function Checkbox(
  { checked, onCheckedChange, label, asSwitch = false, className, id, ...rest },
  ref,
) {
  const fallbackId = useId();
  const inputId = id ?? fallbackId;
  const input = (
    <input
      ref={ref}
      {...rest}
      id={inputId}
      type="checkbox"
      role={asSwitch ? "switch" : undefined}
      className={className ? `checkbox ${className}` : "checkbox"}
      checked={checked}
      onChange={(event) => onCheckedChange(event.currentTarget.checked)}
    />
  );
  if (!label) return input;
  return (
    <label className="checkbox-label" htmlFor={inputId}>
      {input}
      <span>{label}</span>
    </label>
  );
});

export type PasswordInputProps = Omit<InputHTMLAttributes<HTMLInputElement>, "type">;

/** Secret input with a reveal key. The value never leaves the field except through onChange. */
export const PasswordInput = forwardRef<HTMLInputElement, PasswordInputProps>(function PasswordInput(
  { className, disabled, ...rest },
  ref,
) {
  const { t } = useI18n();
  const [visible, setVisible] = useState(false);
  return (
    <span className={className ? `password-input ${className}` : "password-input"}>
      <input
        ref={ref}
        {...rest}
        disabled={disabled}
        type={visible ? "text" : "password"}
        className="input password-input__field"
        autoComplete="off"
        spellCheck={false}
      />
      <button
        type="button"
        className="icon-button password-input__toggle"
        aria-label={t(visible ? "shell.hideSecret" : "shell.showSecret")}
        aria-pressed={visible}
        disabled={disabled}
        onClick={() => setVisible((value) => !value)}
      >
        <UiIcon name={visible ? "eye-off" : "eye"} className="icon--sm" />
      </button>
    </span>
  );
});

/** Determinate bar when `value` is a number in [0, max]; indeterminate when it is undefined. */
export function ProgressBar({ value, max = 100, label }: { value?: number; max?: number; label: string }) {
  const percent = value === undefined || max <= 0 ? undefined : Math.max(0, Math.min(100, (value / max) * 100));
  return (
    <div
      className={percent === undefined ? "progress progress--indeterminate" : "progress"}
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={max}
      aria-valuenow={value}
    >
      <div className="progress__fill" style={{ width: percent === undefined ? undefined : `${percent}%` }} />
    </div>
  );
}
