import { useCallback, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../../api";
import { isSettingsConflict } from "../../components/ProviderDialog/providerForm";
import { object, renameSelections } from "../../components/ProviderDialog/registry";
import { toast } from "../../components/Toast/Toast";
import { useAsync } from "../../hooks/useAsync";
import { SaveConflict, useAutosave } from "../../hooks/useAutosave";
import { useI18n } from "../../i18n";
import { mergeDocument, sameValue, setIn, type JsonDocument, type Path } from "../../model/documents";
import type { GlobalConfig } from "../../model/types";
import { platform, type ProviderChanges } from "../../platform";

export const GLOBAL_CONFIG_KEY = ["global-config"] as const;

const NOT_LOADED: JsonDocument = {};

/**
 * Global settings state of the settings page. Nothing has a save button of its own:
 * - a control in the structured cards saves its field at once;
 * - the advanced card saves the whole YAML document when the person leaves the field;
 * - connection and model registry edits save from their dialogs.
 * All three share one revision counter on the server. When another window saved first, form
 * changes are laid over its settings and saved again, unless both changed the same field; a YAML
 * document cannot be merged, so there the person decides.
 */
export function useGlobalSettings() {
  const { t } = useI18n();
  const client = useQueryClient();
  const credentials = platform().capabilities.credentials;
  const query = useAsync<GlobalConfig>(GLOBAL_CONFIG_KEY, api.getGlobalConfig);
  const saved = query.data;
  const [savingProvider, setSavingProvider] = useState(false);

  const remember = useCallback(
    (value: GlobalConfig) => {
      void client.cancelQueries({ queryKey: GLOBAL_CONFIG_KEY, exact: true });
      client.setQueryData(GLOBAL_CONFIG_KEY, value);
      void credentials?.refresh();
      // Project pages show global defaults and template lists derived from these settings.
      void client.invalidateQueries({ queryKey: ["config"] });
      void client.invalidateQueries({ queryKey: ["templates"] });
    },
    [client, credentials],
  );

  const known = () => client.getQueryData<GlobalConfig>(GLOBAL_CONFIG_KEY);
  const reload = async () => {
    await client.refetchQueries({ queryKey: GLOBAL_CONFIG_KEY, exact: true }).catch(() => undefined);
    return known();
  };

  /** Write a document that started from `base`; `part` is the piece of the settings it edits. */
  const write = async <T>(yaml: string, base: T, part: (config: GlobalConfig) => T): Promise<T> => {
    const current = known();
    if (!current) throw new Error(t("globalSettings.notLoaded"));
    if (!sameValue(part(current), base)) throw new SaveConflict(part(current));
    try {
      const value = await api.saveGlobalConfig({ yaml, revision: current.revision, default_template: current.default_template });
      remember(value);
      return part(value);
    } catch (error) {
      if (!isSettingsConflict(error)) throw error;
      const latest = await reload();
      // Without the newer settings there is nothing to compare with: report the refusal itself.
      if (!latest || latest.revision === current.revision) throw error;
      throw new SaveConflict(part(latest));
    }
  };

  const onSaved = () => toast.success(t("settings.globalSaved"));
  const label = t("globalSettings.title");
  const form = useAutosave<JsonDocument>({
    key: ["settings", "", "form"],
    saved: saved?.effective ?? NOT_LOADED,
    loaded: saved !== undefined,
    save: (draft, base) => write(JSON.stringify(draft, null, 2), base, (config) => config.effective),
    pause: 0,
    same: sameValue,
    merge: mergeDocument,
    label,
    onSaved,
  });
  const yaml = useAutosave<string>({
    key: ["settings", "", "yaml"],
    saved: saved?.yaml ?? "",
    loaded: saved !== undefined,
    save: (draft, base) => write(draft, base, (config) => config.yaml),
    pause: null,
    label,
    onSaved,
  });

  return {
    query,
    saved,
    /** The document the cards show, including changes still on their way to the server. */
    effective: form.value,
    form,
    yaml,
    savingProvider,
    /** An edit could not be saved and waits for the person. */
    held: form.held || yaml.held,

    change(path: Path, value: unknown) {
      if (!saved) return;
      form.change((current) => {
        const next = setIn(current, path, value);
        // A preset re-expands its defaults on load and would override the routes chosen here.
        return path[0] === "llm" ? setIn(next, ["llm", "preset"], null) : next;
      });
    },

    /** One connection/model registry write; stage routes follow model renames. */
    async saveProvider({ llm: next, models, provider, revision }: ProviderChanges): Promise<GlobalConfig> {
      if (!saved) throw new Error(t("globalSettings.notLoaded"));
      const savedLlm = object(saved.effective.llm);
      setSavingProvider(true);
      try {
        const value = await api.saveGlobalConfig({
          yaml: JSON.stringify({
            ...saved.effective,
            llm: { ...savedLlm, preset: null, providers: next.providers, models: next.models, ...renameSelections(savedLlm, models) },
          }),
          revision,
          default_template: saved.default_template,
          model_renames: models,
          // Renaming a connection moves its stored key; only a host with a credential store has one.
          ...(credentials && provider ? { provider_renames: { [provider.from]: provider.to } } : {}),
        });
        remember(value);
        return value;
      } catch (error) {
        if (isSettingsConflict(error)) await reload();
        throw error;
      } finally {
        setSavingProvider(false);
      }
    },
  };
}

export type GlobalSettingsState = ReturnType<typeof useGlobalSettings>;
