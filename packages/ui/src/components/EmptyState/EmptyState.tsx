import type { ReactNode } from "react";
import { UiIcon, type IconName } from "../UiIcon/UiIcon";

/** Quiet placeholder for empty lists/tables. */
export function EmptyState({ icon = "file", title, hint, action }: { icon?: IconName; title: string; hint?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty-state">
      <UiIcon name={icon} />
      <span>{title}</span>
      {hint ? <span className="text-caption text-faint">{hint}</span> : null}
      {action}
    </div>
  );
}
