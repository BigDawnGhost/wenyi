import { useRef } from "react";
import { Button } from "../../components/Button/Button";
import { Notice } from "../../components/Notice/Notice";
import { UiIcon } from "../../components/UiIcon/UiIcon";
import { useI18n } from "../../i18n";
import { WhenLoaded } from "./Pending";
import { SettingsSection } from "./SettingsSection";
import { UnsavedBadge } from "./UnsavedBadge";
import type { GlobalSettingsState } from "./useGlobalSettings";

/**
 * The whole global configuration as YAML, saved on its own. It waits while the cards above hold
 * unsaved changes, and the cards wait while it does, so neither overwrites the other.
 */
export function AdvancedCard({ settings, disabled }: { settings: GlobalSettingsState; disabled: boolean }) {
  const { t } = useI18n();
  const textarea = useRef<HTMLTextAreaElement>(null);
  const busy = settings.pending !== undefined;
  const failure = settings.failure?.scope === "yaml" ? settings.failure.message : undefined;
  return (
    <SettingsSection id="settings-advanced" title={t("globalSettings.advanced.title")} actions={<UnsavedBadge show={settings.yamlDirty} />}>
      <WhenLoaded settings={settings}>
        {settings.formDirty ? <p className="settings-unavailable">{t("globalSettings.advanced.blocked")}</p> : null}
        <textarea
          ref={textarea}
          className="textarea textarea--code settings-yaml"
          aria-label={t("globalSettings.advanced.yamlLabel")}
          spellCheck={false}
          value={settings.yamlText}
          placeholder={t("globalSettings.advanced.placeholder")}
          disabled={disabled}
          readOnly={busy || settings.formDirty}
          onChange={(event) => settings.editYaml(event.target.value)}
        />
        {failure ? <Notice>{failure}</Notice> : null}
        <div className="settings-actions">
          <Button
            variant="outline"
            size="sm"
            disabled={!settings.yamlDirty || busy}
            onClick={() => {
              textarea.current?.focus();
              settings.discardYaml();
            }}
          >
            {t("globalSettings.discard")}
          </Button>
          <Button
            variant="primary"
            size="sm"
            icon={<UiIcon name="save" className="icon--sm" />}
            busy={settings.pending === "yaml"}
            disabled={disabled || !settings.yamlDirty || (busy && settings.pending !== "yaml")}
            onClick={() => {
              textarea.current?.focus();
              void settings.saveYaml();
            }}
          >
            {t("globalSettings.save")}
          </Button>
        </div>
      </WhenLoaded>
    </SettingsSection>
  );
}
