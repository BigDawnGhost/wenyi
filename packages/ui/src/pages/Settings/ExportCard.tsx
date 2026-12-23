import { useId } from "react";
import { object } from "../../components/ProviderDialog/registry";
import { Select } from "../../components/Select/Select";
import { useI18n } from "../../i18n";
import { WhenLoaded } from "./Pending";
import { SETTINGS_CONTROL_CLASSNAME, SettingsRow, SettingsRows, SettingsSection } from "./SettingsSection";
import { ToggleRow } from "./ToggleRow";
import { UnsavedBadge } from "./UnsavedBadge";
import type { GlobalSettingsState } from "./useGlobalSettings";

/** Default export layout (`output.*` of the global configuration). */
export function ExportCard({ settings, disabled }: { settings: GlobalSettingsState; disabled: boolean }) {
  const { t } = useI18n();
  const orderId = useId();
  const output = object(settings.effective.output);
  const order = output.bilingual_order === "source_first" ? "source_first" : "target_first";
  return (
    <SettingsSection
      id="settings-export"
      title={t("globalSettings.export.title")}
      meta={t("globalSettings.globalDefault")}
      actions={<UnsavedBadge show={settings.changed(["output"])} />}
    >
      <WhenLoaded settings={settings}>
        <SettingsRows>
          <SettingsRow label={t("settings.bilingualOrder")} description={t("globalSettings.export.orderDesc")} htmlFor={orderId}>
            <Select
              id={orderId}
              label={t("settings.bilingualOrder")}
              className={SETTINGS_CONTROL_CLASSNAME}
              value={order}
              disabled={disabled}
              options={[
                { value: "target_first", label: t("settings.translationFirst") },
                { value: "source_first", label: t("settings.sourceFirst") },
              ]}
              onValueChange={(value) => settings.change(["output", "bilingual_order"], value)}
            />
          </SettingsRow>
          <ToggleRow
            label={t("settings.includeAnAboutThisTranslationPage")}
            checked={output.about_page !== false}
            disabled={disabled}
            onChange={(checked) => settings.change(["output", "about_page"], checked)}
          />
          <ToggleRow
            label={t("settings.preserveSourceFormattingInBilingualOutput")}
            description={t("settings.preserveSourceStyleHelp")}
            checked={Boolean(output.bilingual_preserve_source_style)}
            disabled={disabled}
            onChange={(checked) => settings.change(["output", "bilingual_preserve_source_style"], checked)}
          />
        </SettingsRows>
      </WhenLoaded>
    </SettingsSection>
  );
}
