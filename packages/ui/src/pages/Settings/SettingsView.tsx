import { useEffect, useRef, useState, type ReactNode } from "react";
import { useIsMutating } from "@tanstack/react-query";
import { api } from "../../api";
import { AutosaveNote } from "../../components/AutosaveNote/AutosaveNote";
import { Notice } from "../../components/Notice/Notice";
import { availableSettingsSections } from "../../components/SettingsSidebar/sections";
import { useAsync } from "../../hooks/useAsync";
import { useUnsavedDrafts } from "../../hooks/useAutosave";
import { hashFor, type SettingsSectionId } from "../../hooks/useRoute";
import { useI18n } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import type { Capabilities } from "../../model/types";
import { platform } from "../../platform";
import { AdvancedCard } from "./AdvancedCard";
import { ExportCard } from "./ExportCard";
import { GeneralCard } from "./GeneralCard";
import { HostBoundary } from "./HostBoundary";
import { PdfCard } from "./PdfCard";
import { ProvidersCard } from "./ProvidersCard";
import { StageModelsCard } from "./StageModelsCard";
import { useGlobalSettings } from "./useGlobalSettings";
import { WorkflowCard } from "./WorkflowCard";
import "./SettingsView.css";

function LoadError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const { t } = useI18n();
  return (
    <Notice>
      <span>{errorMessage(error, t)}</span>{" "}
      <button type="button" className="link settings-retry" onClick={onRetry}>
        {t("common.retry")}
      </button>
    </Notice>
  );
}

/** One section's cards; inactive sections stay mounted (hidden) so what was typed there survives. */
function SectionGroup({ id, active, children }: { id: SettingsSectionId; active: SettingsSectionId; children: ReactNode }) {
  return (
    <div className="settings-group" data-section={id} hidden={id !== active}>
      {children}
    </div>
  );
}

/**
 * Global settings, one section at a time: the settings sidebar picks the section and this sheet
 * shows it under the section's name. General applies at once on this device; export, stage
 * models, workflow and PDF save each change as it is made; connections save from their dialog;
 * Advanced saves the whole YAML on leaving the field; host sections (diagnostics, updates) follow.
 * Every section stays mounted while settings load, reload or switch, so a host section never
 * remounts, takes focus or drops what was typed into it.
 */
export function SettingsView({ section = "general" }: { section?: SettingsSectionId }) {
  const { t, locale } = useI18n();
  const capabilities = useAsync<Capabilities>(["capabilities"], api.capabilities);
  const settings = useGlobalSettings();
  const [installing, setInstalling] = useState(false);
  const mutations = useIsMutating();
  const heading = useRef<HTMLHeadingElement>(null);
  const host = platform().capabilities;
  const Diagnostics = host.diagnostics?.Section;
  const Updates = host.updates?.Section;
  const title =
    availableSettingsSections(t, locale).find((entry) => entry.id === section)?.label ?? t("settings.sectionGeneral");
  const scroller = useRef<HTMLDivElement>(null);
  // A new section starts at its top, like a new page.
  useEffect(() => {
    scroller.current?.scrollTo?.(0, 0);
  }, [section]);

  const loaded = !!settings.saved;
  const { form, yaml, savingProvider } = settings;
  const formDisabled = !loaded || installing || savingProvider || yaml.unsaved;
  const unsaved = useUnsavedDrafts();

  return (
    <div className="view settings-view">
      <div className="view-scroll" ref={scroller}>
        <div className="view-wrap">
          <header className="settings-head">
            <h1 ref={heading} tabIndex={-1}>{title}</h1>
          </header>
          {settings.query.error ? <LoadError error={settings.query.error} onRetry={settings.query.reload} /> : null}
          {capabilities.error ? <LoadError error={capabilities.error} onRetry={capabilities.reload} /> : null}
          <AutosaveNote edit={form} blocked={formDisabled} returnFocus={() => heading.current} />
          {yaml.held && section !== "advanced" ? (
            <Notice tone="info">
              {t("globalSettings.formBlocked")}{" "}
              <a className="link" href={hashFor({ name: "settings", section: "advanced" })}>
                {t("globalSettings.openAdvanced")}
              </a>
            </Notice>
          ) : null}

          <div className="settings-col">
            <SectionGroup id="general" active={section}>
              <GeneralCard />
              <ExportCard settings={settings} disabled={formDisabled} />
            </SectionGroup>
            <SectionGroup id="providers" active={section}>
              <ProvidersCard settings={settings} capabilities={capabilities.data} blocked={installing || savingProvider || form.unsaved || yaml.unsaved} />
            </SectionGroup>
            <SectionGroup id="defaults" active={section}>
              <StageModelsCard
                settings={settings}
                capabilities={capabilities.data}
                capabilitiesFailed={!!capabilities.error}
                disabled={formDisabled}
              />
            </SectionGroup>
            <SectionGroup id="workflow" active={section}>
              <WorkflowCard settings={settings} disabled={formDisabled} />
            </SectionGroup>
            <SectionGroup id="pdf" active={section}>
              <PdfCard settings={settings} disabled={formDisabled} installing={installing} backends={capabilities.data?.pdf.backends ?? []} />
            </SectionGroup>
            <SectionGroup id="advanced" active={section}>
              <AdvancedCard settings={settings} disabled={!loaded || installing} />
            </SectionGroup>
            {Diagnostics ? (
              <SectionGroup id="diagnostics" active={section}>
                <HostBoundary>
                  <Diagnostics />
                </HostBoundary>
              </SectionGroup>
            ) : null}
            {Updates ? (
              <SectionGroup id="updates" active={section}>
                <HostBoundary>
                  <Updates blocked={!loaded || unsaved || savingProvider || mutations > 0} onInstalling={setInstalling} />
                </HostBoundary>
              </SectionGroup>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  );
}
