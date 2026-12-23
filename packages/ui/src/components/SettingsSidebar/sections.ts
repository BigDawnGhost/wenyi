import type { MessageKey } from "../../i18n";
import type { SettingsSectionId } from "../../hooks/useRoute";
import { platform } from "../../platform";
import type { IconName } from "../UiIcon/UiIcon";

type HostSection = "diagnostics" | "updates";
type SectionEntry = { id: SettingsSectionId; icon: IconName } & (
  | { label: MessageKey; capability?: never }
  | { label?: never; capability: HostSection }
);

/** Sidebar order of the global settings sections; host sections appear only where supplied. */
const SECTIONS: SectionEntry[] = [
  { id: "general", icon: "settings", label: "settings.sectionGeneral" },
  { id: "providers", icon: "database", label: "settings.sectionProviders" },
  { id: "defaults", icon: "layers", label: "settings.stageModels" },
  { id: "workflow", icon: "list", label: "settings.sectionWorkflow" },
  { id: "pdf", icon: "file", label: "settings.sectionPdf" },
  { id: "advanced", icon: "sliders", label: "settings.sectionAdvanced" },
  { id: "diagnostics", icon: "info", capability: "diagnostics" },
  { id: "updates", icon: "download", capability: "updates" },
];

export type SettingsSectionLink = { id: SettingsSectionId; icon: IconName; label: string };

/** The sections this host offers, labelled in the current language. */
export function availableSettingsSections(
  t: (key: MessageKey) => string,
  locale: string,
): SettingsSectionLink[] {
  const host = platform().capabilities;
  return SECTIONS.flatMap((entry) => {
    if (!entry.capability) return [{ id: entry.id, icon: entry.icon, label: t(entry.label) }];
    const capability = host[entry.capability];
    return capability ? [{ id: entry.id, icon: entry.icon, label: capability.label(locale) }] : [];
  });
}

/** A requested section this host does not offer opens General instead. */
export function resolveSettingsSection(
  requested: SettingsSectionId | undefined,
  available: readonly SettingsSectionLink[],
): SettingsSectionId {
  return available.some((entry) => entry.id === requested) ? (requested as SettingsSectionId) : "general";
}
