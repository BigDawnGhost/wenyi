import type { ReactNode } from "react";
import { useI18n } from "../../i18n";
import type { GlobalSettingsState } from "./useGlobalSettings";

/** Card body that waits for the saved settings instead of showing invented defaults. */
export function WhenLoaded({ settings, children }: { settings: GlobalSettingsState; children: ReactNode }) {
  const { t } = useI18n();
  if (settings.saved) return <>{children}</>;
  return (
    <p className="settings-unavailable" role={settings.query.error ? undefined : "status"}>
      {t(settings.query.error ? "globalSettings.loadFailed" : "globalSettings.loading")}
    </p>
  );
}
