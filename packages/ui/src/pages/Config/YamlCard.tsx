import { useEffect, useRef, useState } from "react";
import { AutosaveNote } from "../../components/AutosaveNote/AutosaveNote";
import { UiIcon } from "../../components/UiIcon/UiIcon";
import { useI18n } from "../../i18n";
import type { ConfigEditor } from "./useConfigEditor";

/**
 * The project document as YAML, saved on leaving the field. It is read-only while a task runs or
 * a change made with the other controls is not saved. A refused document stays here with the
 * server's explanation below it.
 */
export function YamlCard({ editor, savedYaml, readOnly }: { editor: ConfigEditor; savedYaml: string; readOnly: boolean }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const { yaml, form } = editor;
  // A refused document opens the card so the explanation and the text are visible together.
  useEffect(() => {
    if (yaml.held) setOpen(true);
  }, [yaml.held]);
  return (
    <details className="card ov-usage config-yaml" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="config-yaml__summary">
        <span className="card__title">{t("projectConfig.yaml")}</span>
        <UiIcon name="chevron-down" className="icon--sm config-yaml__caret" />
      </summary>
      <div className="config-yaml__body">
        <p className="config-empty">{t(form.held ? "projectConfig.yamlLockedByForm" : "projectConfig.yamlHint")}</p>
        <textarea
          ref={textarea}
          className="textarea textarea--code config-yaml__code"
          aria-label={t("projectConfig.yamlLabel")}
          aria-describedby="config-yaml-note"
          spellCheck={false}
          value={yaml.value}
          readOnly={readOnly || form.unsaved}
          onChange={(event) => yaml.change(event.target.value)}
          onBlur={yaml.leave}
          onKeyDown={(event) => {
            if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
              event.preventDefault();
              yaml.save();
            }
          }}
        />
        <AutosaveNote
          edit={yaml}
          id="config-yaml-note"
          hint="leave"
          latest={savedYaml}
          blocked={readOnly}
          returnFocus={() => textarea.current}
        />
      </div>
    </details>
  );
}
