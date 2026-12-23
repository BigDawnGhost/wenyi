import { useEffect, useState } from "react";
import { UiIcon } from "../../components/UiIcon/UiIcon";
import { useI18n } from "../../i18n";
import { FailureNotice } from "./ConfigParts";
import type { ConfigEditor } from "./useConfigEditor";

/**
 * The project document as YAML. Editing it pins the other controls until the text is saved or
 * discarded; while those controls hold a draft, or a task runs, the text stays readable but
 * read-only. A rejected save keeps the text and shows the server's explanation right below it.
 */
export function YamlCard({ editor, readOnly, onRetry }: { editor: ConfigEditor; readOnly: boolean; onRetry: () => void }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const failure = editor.failure?.fromYaml ? editor.failure.error : undefined;
  // A failed YAML save opens the editor so the explanation and the text are visible together.
  useEffect(() => {
    if (failure) setOpen(true);
  }, [failure]);
  return (
    <details className="card ov-usage config-yaml" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="config-yaml__summary">
        <span className="card__title">{t("projectConfig.yaml")}</span>
        <span className="card__meta">{t(editor.yamlDirty ? "projectConfig.yamlEdited" : "projectConfig.yamlMeta")}</span>
        <UiIcon name="chevron-down" className="icon--sm config-yaml__caret" />
      </summary>
      <div className="config-yaml__body">
        <p className="config-empty">{t(editor.formDirty ? "projectConfig.yamlLockedByForm" : "projectConfig.yamlHint")}</p>
        <textarea
          className="textarea textarea--code config-yaml__code"
          aria-label={t("projectConfig.yamlLabel")}
          spellCheck={false}
          value={editor.yaml}
          readOnly={readOnly || editor.saving || editor.formDirty}
          onChange={(event) => editor.editYaml(event.target.value)}
        />
        <FailureNotice error={failure} onRetry={readOnly ? undefined : onRetry} />
      </div>
    </details>
  );
}
