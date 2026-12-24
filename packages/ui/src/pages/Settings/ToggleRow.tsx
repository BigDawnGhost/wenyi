import { useId, type ReactNode } from "react";
import { Checkbox } from "../../components/Controls/Controls";

/** A settings row whose whole surface toggles one switch. */
export function ToggleRow({
  label,
  description,
  checked,
  disabled = false,
  onChange,
}: {
  label: ReactNode;
  description?: ReactNode;
  checked: boolean;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
}) {
  const id = useId();
  return (
    <label className="settings-row settings-row--toggle" htmlFor={id} data-disabled={disabled ? "true" : undefined}>
      <span className="settings-row__text">
        <span className="settings-row__label">{label}</span>
        {description ? <span className="settings-row__desc">{description}</span> : null}
      </span>
      <Checkbox id={id} asSwitch checked={checked} disabled={disabled} onCheckedChange={onChange} />
    </label>
  );
}
