import { useRef, useState } from "react";
import { api } from "../../api";
import type { ProjectConfig } from "../../model/types";
import { saveBody, type ConfigDocument } from "./configDocument";

const EMPTY: ConfigDocument = {};

/**
 * Unsaved edits of one project's configuration. Structured controls edit a copy of the effective
 * document; the YAML editor edits text. Only one kind of draft exists at a time (the browser has
 * no YAML parser to merge them), so each locks the other until it is saved or discarded. A failed
 * save keeps the draft so the user can correct it and retry.
 */
export function useConfigEditor(
  pid: string,
  saved: ProjectConfig | undefined,
  { onSaved, onFailed }: { onSaved: (value: ProjectConfig) => void; onFailed?: (error: unknown) => void },
) {
  const [draft, setDraft] = useState<ConfigDocument>();
  const [yamlText, setYamlText] = useState<string>();
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState<{ error: unknown; fromYaml: boolean }>();
  const inFlight = useRef(false);

  const yamlDirty = yamlText !== undefined;
  const formDirty = draft !== undefined;

  return {
    effective: draft ?? saved?.effective ?? EMPTY,
    yaml: yamlText ?? saved?.yaml ?? "",
    yamlDirty,
    formDirty,
    dirty: yamlDirty || formDirty,
    saving,
    failure,
    change(next: ConfigDocument) {
      if (inFlight.current || yamlDirty || !saved) return;
      setDraft(next);
      setFailure(undefined);
    },
    editYaml(next: string) {
      if (inFlight.current || formDirty || !saved) return;
      setYamlText(next === saved.yaml ? undefined : next);
      setFailure(undefined);
    },
    /** Resolves true once the server accepted the draft. */
    async save(): Promise<boolean> {
      const body = saveBody(draft, yamlText);
      if (!saved || body === undefined || inFlight.current) return false;
      inFlight.current = true;
      setSaving(true);
      setFailure(undefined);
      try {
        const value = await api.saveConfig(pid, body);
        onSaved(value);
        setDraft(undefined);
        setYamlText(undefined);
        return true;
      } catch (error) {
        setFailure({ error, fromYaml: yamlText !== undefined });
        onFailed?.(error);
        return false;
      } finally {
        inFlight.current = false;
        setSaving(false);
      }
    },
    discard() {
      if (inFlight.current) return;
      setDraft(undefined);
      setYamlText(undefined);
      setFailure(undefined);
    },
  };
}

export type ConfigEditor = ReturnType<typeof useConfigEditor>;
