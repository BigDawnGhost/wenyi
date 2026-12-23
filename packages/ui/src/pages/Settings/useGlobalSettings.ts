import { useCallback, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../../api";
import { isSettingsConflict } from "../../components/ProviderDialog/providerForm";
import { object, renameSelections } from "../../components/ProviderDialog/registry";
import { toast } from "../../components/Toast/Toast";
import { useAsync } from "../../hooks/useAsync";
import { useI18n } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import type { GlobalConfig, GlobalConfigInput } from "../../model/types";
import { platform, type ProviderChanges } from "../../platform";
import { applyDraft, EMPTY_DRAFT, touches, withChange, type Document, type Draft, type Path } from "./draft";

export const GLOBAL_CONFIG_KEY = ["global-config"] as const;

type Scope = "form" | "yaml" | "provider";

/**
 * Global settings state of the settings page.
 *
 * Three kinds of writes share one revision counter on the server:
 * - the structured cards collect field changes in a draft and save them from the save bar;
 * - the advanced card edits the whole YAML document and saves it on its own;
 * - connection and model registry edits save at once from their dialogs.
 * Each unsaved edit is pinned to the revision it started from. A `settings_conflict` reloads the
 * saved settings and keeps the edit, and the person decides whether to save it again.
 */
export function useGlobalSettings() {
  const { t } = useI18n();
  const client = useQueryClient();
  const credentials = platform().capabilities.credentials;
  const query = useAsync<GlobalConfig>(GLOBAL_CONFIG_KEY, api.getGlobalConfig);
  const saved = query.data;
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const [draftRevision, setDraftRevision] = useState<number>();
  const [yaml, setYaml] = useState<string>();
  const [yamlRevision, setYamlRevision] = useState<number>();
  const [pending, setPending] = useState<Scope>();
  const [failure, setFailure] = useState<{ scope: "form" | "yaml"; message: string }>();
  const inFlight = useRef(false);

  const effective = useMemo<Document>(() => (saved ? applyDraft(saved.effective, draft) : {}), [saved, draft]);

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

  /** Reload after a conflict; answers the revision the next save should build on. */
  const reload = async () => {
    await client.refetchQueries({ queryKey: GLOBAL_CONFIG_KEY, exact: true }).catch(() => undefined);
    return client.getQueryData<GlobalConfig>(GLOBAL_CONFIG_KEY)?.revision;
  };

  const write = async (scope: "form" | "yaml", body: GlobalConfigInput, onSaved: () => void): Promise<boolean> => {
    if (inFlight.current) return false;
    inFlight.current = true;
    setPending(scope);
    setFailure(undefined);
    try {
      remember(await api.saveGlobalConfig(body));
      onSaved();
      toast.success(t("settings.globalSaved"));
      return true;
    } catch (error) {
      if (isSettingsConflict(error)) {
        const revision = await reload();
        if (scope === "form") setDraftRevision(revision);
        else setYamlRevision(revision);
        setFailure({ scope, message: t(scope === "form" ? "globalSettings.conflictReloaded" : "globalSettings.yamlConflict") });
      } else {
        setFailure({ scope, message: errorMessage(error, t) });
      }
      return false;
    } finally {
      inFlight.current = false;
      setPending(undefined);
    }
  };

  const formDirty = draft.size > 0;
  const yamlDirty = yaml !== undefined;

  return {
    query,
    saved,
    /** The saved document with the unsaved form changes laid over it. */
    effective,
    pending,
    failure,
    formDirty,
    /** Number of changed fields waiting in the save bar. */
    changeCount: draft.size,
    /** Whether the unsaved form changes include this field or section. */
    changed: (prefix: Path) => touches(draft, prefix),
    yamlDirty,
    yamlText: yaml ?? saved?.yaml ?? "",

    change(path: Path, value: unknown) {
      if (!saved || inFlight.current) return;
      const next = withChange(draft, saved.effective, path, value);
      setDraft(next);
      setDraftRevision(next.size ? draftRevision ?? saved.revision : undefined);
    },
    saveForm(): Promise<boolean> {
      if (!saved || !formDirty) return Promise.resolve(false);
      return write(
        "form",
        { yaml: JSON.stringify(effective, null, 2), revision: draftRevision ?? saved.revision, default_template: saved.default_template },
        () => {
          setDraft(EMPTY_DRAFT);
          setDraftRevision(undefined);
        },
      );
    },
    discardForm() {
      if (inFlight.current) return;
      setDraft(EMPTY_DRAFT);
      setDraftRevision(undefined);
      setFailure((current) => (current?.scope === "form" ? undefined : current));
    },

    editYaml(text: string) {
      if (!saved || inFlight.current) return;
      if (text === saved.yaml) {
        setYaml(undefined);
        setYamlRevision(undefined);
      } else {
        setYaml(text);
        setYamlRevision((current) => current ?? saved.revision);
      }
    },
    saveYaml(): Promise<boolean> {
      if (!saved || yaml === undefined) return Promise.resolve(false);
      return write(
        "yaml",
        { yaml, revision: yamlRevision ?? saved.revision, default_template: saved.default_template },
        () => {
          setYaml(undefined);
          setYamlRevision(undefined);
        },
      );
    },
    discardYaml() {
      if (inFlight.current) return;
      setYaml(undefined);
      setYamlRevision(undefined);
      setFailure((current) => (current?.scope === "yaml" ? undefined : current));
    },

    /** One connection/model registry write; stage routes follow model renames. */
    async saveProvider({ llm: next, models, provider, revision }: ProviderChanges): Promise<GlobalConfig> {
      if (!saved) throw new Error(t("globalSettings.notLoaded"));
      const savedLlm = object(saved.effective.llm);
      setPending("provider");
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
        setPending(undefined);
      }
    },
  };
}

export type GlobalSettingsState = ReturnType<typeof useGlobalSettings>;
