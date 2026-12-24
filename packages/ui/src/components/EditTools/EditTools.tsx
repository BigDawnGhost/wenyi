import { useI18n } from "../../i18n";
import { UiIcon } from "../UiIcon/UiIcon";
import "./EditTools.css";

export type EditToolsProps = {
  /** Accessible subject name, e.g. "style analysis" (already translated). */
  label: string;
  editing: boolean;
  onEditingChange: (editing: boolean) => void;
  /** Why editing cannot start right now (shown on the key). */
  editBlocked?: string;
};

/**
 * Floating key on the right edge of a library view, matching the other view tools. It opens the
 * editor and closes it again; the fields save themselves.
 */
export function EditTools({ label, editing, onEditingChange, editBlocked }: EditToolsProps) {
  const { t } = useI18n();
  const name = editing ? t("workbench.editTools.done", { label }) : t("workbench.editTools.edit", { label });
  return (
    <div className="edit-tools" role="toolbar" aria-orientation="vertical" aria-label={t("workbench.editTools.toolbar", { label })}>
      <button
        type="button"
        className="edit-tool bevel"
        aria-label={name}
        title={(!editing && editBlocked) || name}
        disabled={!editing && editBlocked !== undefined}
        onClick={() => onEditingChange(!editing)}
      >
        <UiIcon name={editing ? "check" : "edit"} />
      </button>
    </div>
  );
}
