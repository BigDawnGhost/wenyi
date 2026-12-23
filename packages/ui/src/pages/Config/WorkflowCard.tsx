import { Checkbox } from "../../components/Controls/Controls";
import { useI18n } from "../../i18n";
import { isPrecisionMode, section, withField, WORKFLOW_FLAGS } from "./configDocument";
import { ConfigCard } from "./ConfigParts";
import type { ConfigEditor } from "./useConfigEditor";

/**
 * Pipeline switches of the project, plus the creation-time choices (translation mode, prompt
 * genre) shown as fixed values: the backend refuses to change them on an existing project.
 */
export function WorkflowCard({ editor, disabled }: { editor: ConfigEditor; disabled: boolean }) {
  const { t } = useI18n();
  const pipeline = section(editor.effective, "pipeline");
  const precision = isPrecisionMode(editor.effective);
  const academic = pipeline.prompt_genre === "academic";
  return (
    <ConfigCard title={t("projectConfig.workflow")} meta={t("projectConfig.workflowMeta")}>
      <div className="config-prefs">
        {WORKFLOW_FLAGS.map((flag) => {
          const locked = flag === "polish" && precision;
          const off = disabled || locked;
          const id = `config-flag-${flag}`;
          return (
            <label key={flag} htmlFor={id} className="config-pref-row config-pref-row--toggle" data-disabled={off || undefined}>
              <span className="config-pref-row__text">
                <span>{t(`projectConfig.flag.${flag}`)}</span>
                {locked ? <span className="config-pref-row__hint">{t("projectConfig.polishLocked")}</span> : null}
              </span>
              <Checkbox
                id={id}
                asSwitch
                checked={Boolean(pipeline[flag])}
                disabled={off}
                onCheckedChange={(checked) => editor.change(withField(editor.effective, "pipeline", flag, checked))}
              />
            </label>
          );
        })}
        <div className="config-pref-row">
          <span className="config-pref-row__text">
            <span>{t("projectConfig.translationMode")}</span>
            <span className="config-pref-row__hint">{t("projectConfig.modeLocked")}</span>
          </span>
          <span className="config-pref-row__value">
            {t(precision ? "createProject.precisionMode" : "projectConfig.mode.standard")}
          </span>
        </div>
        <div className="config-pref-row">
          <span className="config-pref-row__text">
            <span>{t("settings.currentStyle")}</span>
            <span className="config-pref-row__hint">{t("settings.promptGenreLocked")}</span>
          </span>
          <span className="config-pref-row__value">
            {t(academic ? "createProject.academicGenre" : "createProject.literaryGenre")}
          </span>
        </div>
      </div>
    </ConfigCard>
  );
}
