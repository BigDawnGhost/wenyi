import { useI18n } from "../../i18n";
import { UiIcon } from "../UiIcon/UiIcon";
import "./EditTools.css";

export type EditToolsProps = {
  /** Accessible subject name, e.g. "style analysis" / "summary" (already translated). */
  label: string;
  editing: boolean;
  onEdit: () => void;
  onCancel: () => void;
  /** Save the edit; without it the save key stays disabled. */
  onSave?: () => void;
  /** A save is in flight: the save key ignores repeat presses and cancel waits. */
  saving?: boolean;
  /** Why saving is refused right now (shown as the save key's tooltip and description). */
  saveBlocked?: string | null;
  /** Why editing cannot start right now (shown on the edit key). */
  editBlocked?: string | null;
};

/**
 * Floating edit keys on the right edge of a library view, matching the other view tools. At
 * rest one edit key sits on the vertical centre; entering edit mode reveals an ✕ key above and
 * a save key below it.
 */
export function EditTools({ label, editing, onEdit, onCancel, onSave, saving = false, saveBlocked = null, editBlocked = null }: EditToolsProps) {
  const { t } = useI18n();
  const saveTitle = saveBlocked ?? t("workbench.editTools.save", { label });
  return (
    <div className="edit-tools" role="toolbar" aria-orientation="vertical" aria-label={t("workbench.editTools.toolbar", { label })}>
      {editing ? (
        <button
          type="button"
          className="edit-tool bevel"
          aria-label={t("workbench.editTools.cancel")}
          title={t("workbench.editTools.cancel")}
          disabled={saving}
          onClick={onCancel}
        >
          <UiIcon name="x" />
        </button>
      ) : null}
      <button
        type="button"
        className="edit-tool bevel"
        aria-label={editing ? t("workbench.editTools.editing", { label }) : t("workbench.editTools.edit", { label })}
        aria-pressed={editing}
        title={editing ? t("workbench.editTools.editingHint") : editBlocked ?? t("workbench.editTools.edit", { label })}
        disabled={editing || editBlocked !== null}
        onClick={onEdit}
      >
        <UiIcon name="edit" />
      </button>
      {editing ? (
        <button
          type="button"
          className="edit-tool bevel"
          aria-label={t("workbench.editTools.save", { label })}
          aria-busy={saving || undefined}
          title={saveTitle}
          disabled={!onSave || saveBlocked !== null}
          onClick={() => {
            if (!saving) onSave?.();
          }}
        >
          <UiIcon name={saving ? "spinner" : "save"} />
        </button>
      ) : null}
    </div>
  );
}
