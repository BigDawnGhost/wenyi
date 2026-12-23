import { useId } from "react";
import { Badge } from "../../components/Badge/Badge";
import { object } from "../../components/ProviderDialog/registry";
import { Select } from "../../components/Select/Select";
import { useI18n } from "../../i18n";
import { platform } from "../../platform";
import { HostBoundary } from "./HostBoundary";
import { WhenLoaded } from "./Pending";
import { SETTINGS_CONTROL_CLASSNAME, SettingsGroupHeader, SettingsRow, SettingsRows, SettingsSection } from "./SettingsSection";
import { UnsavedBadge } from "./UnsavedBadge";
import type { GlobalSettingsState } from "./useGlobalSettings";

/** Product names of the PDF parsers; unknown backends keep their identifier. */
const BACKEND_NAMES: Readonly<Record<string, string>> = { mineru: "MinerU", babeldoc: "BabelDOC" };

/**
 * Default PDF parser (`pipeline.pdf_backend`), plus what a host adds: its MinerU key row and
 * the BabelDOC plugin panel under a subheading with its licence beside it. Host parts sit
 * outside the loading gate so a settings reload never remounts them.
 */
export function PdfCard({
  settings,
  disabled,
  installing,
  backends,
}: {
  settings: GlobalSettingsState;
  disabled: boolean;
  installing: boolean;
  backends: string[];
}) {
  const { t, locale } = useI18n();
  const backendId = useId();
  const host = platform().capabilities;
  const MinerU = host.externalCredentials?.MinerU;
  const plugins = host.plugins;
  const Plugins = plugins?.Section;
  const backend = String(object(settings.effective.pipeline).pdf_backend ?? "");
  const options = [...new Set([...backends, ...(backend ? [backend] : [])])].map((value) => ({
    value,
    label: BACKEND_NAMES[value] ?? value,
  }));

  return (
    <SettingsSection
      id="settings-pdf"
      title={t("globalSettings.pdf.title")}
      meta={t("globalSettings.pdf.meta")}
      actions={<UnsavedBadge show={settings.changed(["pipeline", "pdf_backend"])} />}
    >
      <SettingsRows>
        <WhenLoaded settings={settings}>
          <SettingsRow
            label={t("globalSettings.pdf.backend")}
            description={MinerU ? undefined : t("globalSettings.pdf.mineruEnv")}
            htmlFor={backendId}
          >
            {options.length > 0 ? (
              <Select
                id={backendId}
                label={t("globalSettings.pdf.backend")}
                className={SETTINGS_CONTROL_CLASSNAME}
                value={backend}
                options={options}
                disabled={disabled}
                onValueChange={(value) => settings.change(["pipeline", "pdf_backend"], value)}
              />
            ) : (
              <span className="settings-missing">{t("globalSettings.pdf.noBackends")}</span>
            )}
          </SettingsRow>
        </WhenLoaded>
        {MinerU ? (
          <HostBoundary>
            <MinerU />
          </HostBoundary>
        ) : null}
      </SettingsRows>
      {plugins && Plugins ? (
        <>
          <SettingsGroupHeader>
            {plugins.label(locale)}
            {plugins.license ? <Badge>{plugins.license}</Badge> : null}
          </SettingsGroupHeader>
          <HostBoundary>
            <Plugins disabled={installing} />
          </HostBoundary>
        </>
      ) : null}
    </SettingsSection>
  );
}
