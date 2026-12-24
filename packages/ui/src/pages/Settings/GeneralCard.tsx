import { useId } from "react";
import { Select } from "../../components/Select/Select";
import { isThemePreference, setThemePreference, useTheme } from "../../hooks/useTheme";
import { locales, useI18n } from "../../i18n";
import { isLocale } from "../../i18n/catalog";
import { platform } from "../../platform";
import { HostBoundary } from "./HostBoundary";
import { SETTINGS_CONTROL_CLASSNAME, SettingsRow, SettingsRows, SettingsSection } from "./SettingsSection";

/** Interface language and theme, applied at once on this device, plus host-owned rows. */
export function GeneralCard() {
  const { t, locale, setLocale } = useI18n();
  const theme = useTheme();
  const HostRows = platform().capabilities.generalSettings;
  const languageId = useId();
  const themeId = useId();
  const languages = Object.entries(locales).map(([value, language]) => ({ value, label: language.name }));
  const themes = [
    { value: "light", label: t("theme.light") },
    { value: "dark", label: t("theme.dark") },
    { value: "system", label: t("theme.system") },
  ];
  return (
    <SettingsSection id="settings-general" title={t("globalSettings.general.title")}>
      <SettingsRows>
        <SettingsRow label={t("globalSettings.general.language")} htmlFor={languageId}>
          <Select
            id={languageId}
            label={t("globalSettings.general.language")}
            className={SETTINGS_CONTROL_CLASSNAME}
            value={locale}
            options={languages}
            onValueChange={(value) => {
              if (isLocale(value)) setLocale(value);
            }}
          />
        </SettingsRow>
        <SettingsRow label={t("globalSettings.general.theme")} htmlFor={themeId}>
          <Select
            id={themeId}
            label={t("globalSettings.general.theme")}
            className={SETTINGS_CONTROL_CLASSNAME}
            value={theme}
            options={themes}
            onValueChange={(value) => {
              if (isThemePreference(value)) setThemePreference(value);
            }}
          />
        </SettingsRow>
        {HostRows ? (
          <HostBoundary>
            <HostRows />
          </HostBoundary>
        ) : null}
      </SettingsRows>
    </SettingsSection>
  );
}
