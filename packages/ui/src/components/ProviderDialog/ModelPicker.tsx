import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import type { ModelListResult } from "../../model/types";
import { Button } from "../Button/Button";
import { Dialog } from "../Dialog/Dialog";
import { Notice } from "../Notice/Notice";
import { SearchInput } from "../SearchInput/SearchInput";
import { UiIcon } from "../UiIcon/UiIcon";
import { listingFailure } from "./listingFailure";
import { restoreFocus } from "./focus";
import { isSettingsConflict } from "./providerForm";
import { connectionModels, isModelReferenced, object, splitModelRef, type Document } from "./registry";
import "./ProviderDialog.css";

export type ModelPickerProps = {
  connection: string;
  /** The connection's display name, for the title. */
  name: string;
  llm: Document;
  /** A list the caller just fetched; without it the dialog asks the saved connection. */
  listing?: string[];
  /** The control to focus after the dialog closes. */
  returnFocus: () => HTMLElement | null;
  onClose: () => void;
  /** Receives every registered model, including those of other connections. */
  onSave: (models: Document) => Promise<unknown>;
};

/** Choose which of a saved connection's models can be used, from its own list. */
export function ModelPicker({ connection, name, llm, listing, returnFocus, onClose, onSave }: ModelPickerProps) {
  const { t } = useI18n();
  const formId = useId();
  const search = useRef<HTMLInputElement>(null);
  const models = object(llm.models);
  const provider = object(object(llm.providers)[connection]);
  const [registered] = useState(() => connectionModels(llm, connection));
  const [selected, setSelected] = useState<ReadonlySet<string>>(() => new Set(registered));
  // Names typed here stay listed after they are unticked.
  const [typed, setTyped] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<ModelListResult | "failed" | undefined>(() =>
    listing ? { ok: true, models: listing, category: "ok", message: "", status_code: null } : undefined,
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string>();
  const loaded = useRef(!!listing);

  const returnFocusRef = useRef(returnFocus);
  useEffect(() => {
    returnFocusRef.current = returnFocus;
  }, [returnFocus]);
  useEffect(() => {
    search.current?.focus();
    return () => restoreFocus(returnFocusRef.current());
  }, []);

  const load = useCallback(async () => {
    setResult(undefined);
    try {
      setResult(await api.listRemoteModels({ connection, provider, api_key: null }));
    } catch {
      setResult("failed");
    }
  }, [connection, provider]);
  useEffect(() => {
    if (loaded.current) return;
    loaded.current = true;
    void load();
  }, [load]);

  const names = useMemo(
    () => [...new Set([...registered, ...typed, ...(typeof result === "object" ? result.models : [])])],
    [registered, typed, result],
  );
  const text = query.trim();
  const shown = useMemo(() => {
    const filter = text.toLowerCase();
    return filter ? names.filter((model) => model.toLowerCase().includes(filter)) : names;
  }, [names, text]);
  const locked = (model: string) => isModelReferenced(llm, `${connection}/${model}`);
  const toggle = (model: string) =>
    setSelected((current) => {
      const next = new Set(current);
      if (!next.delete(model)) next.add(model);
      return next;
    });
  const add = () => {
    setTyped((current) => [...current, text]);
    setSelected((current) => new Set(current).add(text));
    setQuery("");
    search.current?.focus();
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (saving) return;
    const unchanged = selected.size === registered.length && registered.every((model) => selected.has(model));
    if (unchanged) return onClose();
    setSaving(true);
    setError(undefined);
    try {
      await onSave({
        ...Object.fromEntries(Object.entries(models).filter(([ref]) => splitModelRef(ref).provider !== connection)),
        ...Object.fromEntries([...selected].map((model) => [`${connection}/${model}`, models[`${connection}/${model}`] ?? {}])),
      });
      onClose();
    } catch (reason) {
      setError(isSettingsConflict(reason) ? t("globalSettings.conflictReloaded") : errorMessage(reason, t));
      setSaving(false);
    }
  };
  const close = () => {
    if (!saving) onClose();
  };
  const failure =
    result === "failed" ? t("modelList.failed") : result && !result.ok ? listingFailure(t, result.category) : undefined;

  return (
    <Dialog
      open
      title={t("modelPicker.title", { name })}
      onClose={close}
      width={520}
      footer={
        <>
          <p role="status" className="provider-hint model-picker__count">
            {t("modelPicker.selected", { count: selected.size })}
          </p>
          <Button variant="outline" size="sm" disabled={saving} onClick={close}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" form={formId} variant="primary" size="sm" busy={saving} icon={<UiIcon name="save" className="icon--sm" />}>
            {t("common.save")}
          </Button>
        </>
      }
    >
      <form id={formId} className="provider-form" onSubmit={(event) => void submit(event)}>
        <SearchInput
          ref={search}
          value={query}
          autoComplete="off"
          spellCheck={false}
          aria-label={t("modelPicker.search")}
          placeholder={t("modelPicker.search")}
          onValueChange={setQuery}
          onKeyDown={(event) => {
            if (event.key !== "Enter" || !text) return;
            // Enter acts on the typed name; only an empty field submits the dialog.
            event.preventDefault();
            if (!names.includes(text)) add();
            else if (!locked(text)) toggle(text);
          }}
        />
        {text && !names.includes(text) ? (
          <button type="button" className="provider-add-model" onClick={add}>
            <UiIcon name="plus" className="icon--sm" />
            <span>{t("modelPicker.add", { name: text })}</span>
          </button>
        ) : null}
        {failure ? (
          <div className="spread">
            <p role="alert" className="provider-error">{failure}</p>
            <Button variant="outline" size="sm" onClick={() => void load()}>
              {t("common.retry")}
            </Button>
          </div>
        ) : null}
        <fieldset className="provider-fieldset" disabled={saving}>
          <legend className="sr-only">{t("providerSettings.models")}</legend>
          <ul className="model-picker__list">
            {shown.map((model) => {
              const inUse = selected.has(model) && locked(model);
              return (
                <li key={model}>
                  <label className="model-picker__item">
                    <input type="checkbox" className="checkbox" checked={selected.has(model)} disabled={inUse} onChange={() => toggle(model)} />
                    <span className="model-picker__name">{model}</span>
                    {inUse ? <span className="provider-hint">{t("modelPicker.inUse")}</span> : null}
                  </label>
                </li>
              );
            })}
          </ul>
        </fieldset>
        {!result ? <p role="status" className="provider-hint">{t("modelPicker.loading")}</p> : null}
        {typeof result === "object" && result.ok && !result.models.length ? (
          <p className="provider-hint">{t("modelList.empty")}</p>
        ) : null}
      </form>
      {error ? <Notice>{error}</Notice> : null}
    </Dialog>
  );
}
