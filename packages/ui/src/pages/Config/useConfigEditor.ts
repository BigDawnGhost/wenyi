import { api } from "../../api";
import { useAutosave } from "../../hooks/useAutosave";
import { useI18n } from "../../i18n";
import { mergeDocument, sameValue, type JsonDocument } from "../../model/documents";
import type { ProjectConfig } from "../../model/types";

const NOT_LOADED: JsonDocument = {};

/**
 * One project's configuration, saved as it is edited. Structured controls edit a copy of the
 * effective document and save each change at once; the YAML editor saves its text when the person
 * leaves the field, because half-typed YAML is not valid. The browser has no YAML parser to merge
 * the two, so each waits while the other is not saved. A refused edit stays for correction.
 */
export function useConfigEditor(
  pid: string,
  saved: ProjectConfig | undefined,
  {
    blocked,
    onStored,
    onSaved,
    onFailed,
  }: {
    /** A run owns the project; the backend refuses the write. */
    blocked: boolean;
    /** The server accepted a write and answered with the new configuration. */
    onStored: (value: ProjectConfig) => void;
    /** Every change so far is saved. */
    onSaved?: () => void;
    onFailed?: (error: unknown) => void;
  },
) {
  const { t } = useI18n();
  const write = async (body: string) => {
    try {
      const value = await api.saveConfig(pid, body);
      onStored(value);
      return value;
    } catch (error) {
      onFailed?.(error);
      throw error;
    }
  };
  const label = t("projectConfig.title");
  const form = useAutosave<JsonDocument>({
    key: ["config", pid, "form"],
    saved: saved?.effective ?? NOT_LOADED,
    loaded: saved !== undefined,
    save: async (draft) => (await write(JSON.stringify(draft, null, 2))).effective,
    pause: 0,
    blocked,
    same: sameValue,
    merge: mergeDocument,
    label,
    onSaved,
  });
  const yaml = useAutosave<string>({
    key: ["config", pid, "yaml"],
    saved: saved?.yaml ?? "",
    loaded: saved !== undefined,
    save: async (draft) => (await write(draft)).yaml,
    pause: null,
    blocked,
    label,
    onSaved,
  });

  return {
    /** The document the controls show, including changes still on their way to the server. */
    effective: form.value,
    form,
    yaml,
    unsaved: form.unsaved || yaml.unsaved,
    change(next: JsonDocument) {
      if (saved) form.change(next);
    },
  };
}

export type ConfigEditor = ReturnType<typeof useConfigEditor>;
