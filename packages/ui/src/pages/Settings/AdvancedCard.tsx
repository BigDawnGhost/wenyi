import { useRef } from "react";
import { AutosaveNote } from "../../components/AutosaveNote/AutosaveNote";
import { useI18n } from "../../i18n";
import { WhenLoaded } from "./Pending";
import { SettingsSection } from "./SettingsSection";
import type { GlobalSettingsState } from "./useGlobalSettings";

/**
 * The whole global configuration as YAML. Half-typed YAML is not valid, so it saves when the
 * person leaves the field; a refused document stays here with the reason. The field waits while a
 * card's change is being saved, and the cards wait for the YAML, so neither overwrites the other.
 */
export function AdvancedCard({ settings, disabled }: { settings: GlobalSettingsState; disabled: boolean }) {
  const { t } = useI18n();
  const textarea = useRef<HTMLTextAreaElement>(null);
  const { yaml, form } = settings;
  return (
    <SettingsSection id="settings-advanced" title={t("globalSettings.advanced.title")}>
      <WhenLoaded settings={settings}>
        {form.held ? <p className="settings-unavailable">{t("globalSettings.advanced.blocked")}</p> : null}
        <textarea
          ref={textarea}
          className="textarea textarea--code settings-yaml"
          aria-label={t("globalSettings.advanced.yamlLabel")}
          aria-describedby="settings-yaml-note"
          spellCheck={false}
          value={yaml.value}
          placeholder={t("globalSettings.advanced.placeholder")}
          disabled={disabled}
          readOnly={form.unsaved}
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
          id="settings-yaml-note"
          hint="leave"
          latest={settings.saved?.yaml}
          blocked={disabled}
          returnFocus={() => textarea.current}
        />
      </WhenLoaded>
    </SettingsSection>
  );
}
