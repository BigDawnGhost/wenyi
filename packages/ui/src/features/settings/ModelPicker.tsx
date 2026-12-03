import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent } from "react";
import { Plus } from "lucide-react";
import { api } from "../../api/client";
import type { ModelListResult } from "../../api/types";
import { Button } from "../../components/ui/button";
import { ErrorNotice } from "../../components/ui/data";
import { Input } from "../../components/ui/form";
import { Dialog } from "../../components/ui/misc";
import { useI18n } from "../../i18n";
import { listingFailure } from "./listingFailure";
import { isModelReferenced, object, splitModelRef, type Document } from "./registryEdits";

/** Choose which of a saved connection's models can be used, from its own list. */
export function ModelPicker({ connection, name, llm, listing, returnFocus, onClose, onSave }: {
  connection: string;
  name: string;
  llm: Document;
  /** A list the caller just fetched; without it the dialog asks the saved connection. */
  listing?: string[];
  returnFocus: () => HTMLElement | null;
  onClose: () => void;
  /** Receives every registered model, including those of other connections. */
  onSave: (models: Document) => Promise<unknown>;
}) {
  const { t } = useI18n();
  const form = useId();
  const search = useRef<HTMLInputElement>(null);
  const models = object(llm.models);
  const provider = object(llm.providers)[connection];
  const [registered] = useState(() => Object.keys(models)
    .map(splitModelRef).filter(ref => ref.provider === connection).map(ref => ref.model));
  const [selected, setSelected] = useState<ReadonlySet<string>>(() => new Set(registered));
  // Names typed here stay listed after they are unticked.
  const [typed, setTyped] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<ModelListResult | "failed" | undefined>(() =>
    listing && { ok: true, models: listing, category: "ok", message: "", status_code: null });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>();
  const loaded = useRef(!!listing);
  const load = useCallback(async () => {
    setResult(undefined);
    try {
      setResult(await api.listModels({ connection, provider: object(provider), api_key: null }));
    } catch {
      setResult("failed");
    }
  }, [connection, provider]);
  useEffect(() => {
    if (loaded.current) return;
    loaded.current = true;
    void load();
  }, [load]);
  const names = useMemo(() => [...new Set([
    ...registered, ...typed, ...(typeof result === "object" ? result.models : []),
  ])], [registered, typed, result]);
  const text = query.trim();
  const shown = useMemo(() => {
    const filter = text.toLowerCase();
    return filter ? names.filter(model => model.toLowerCase().includes(filter)) : names;
  }, [names, text]);
  const locked = (model: string) => isModelReferenced(llm, `${connection}/${model}`);
  const toggle = (model: string) => setSelected(current => {
    const next = new Set(current);
    if (!next.delete(model)) next.add(model);
    return next;
  });
  const add = () => {
    setTyped(current => [...current, text]);
    setSelected(current => new Set(current).add(text));
    setQuery("");
    search.current?.focus();
  };
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (saving) return;
    const unchanged = selected.size === registered.length && registered.every(model => selected.has(model));
    if (unchanged) return onClose();
    setSaving(true);
    setError(undefined);
    try {
      await onSave({
        ...Object.fromEntries(Object.entries(models).filter(([ref]) => splitModelRef(ref).provider !== connection)),
        ...Object.fromEntries([...selected].map(model =>
          [`${connection}/${model}`, models[`${connection}/${model}`] ?? {}])),
      });
      onClose();
    } catch (reason) {
      setError(reason);
      setSaving(false);
    }
  };
  const failure = result === "failed" ? t("modelList.failed")
    : result && !result.ok ? listingFailure(t, result.category) : undefined;
  return (
    <Dialog open title={t("modelPicker.title", { name })} initialFocus={search}
      returnFocus={returnFocus} closeDisabled={saving} onClose={onClose}
      footer={<>
        <p role="status" className="mr-auto text-sm text-muted-foreground">
          {t("modelPicker.selected", { count: selected.size })}
        </p>
        <Button variant="outline" disabled={saving} onClick={onClose}>{t("common.cancel")}</Button>
        <Button type="submit" form={form} disabled={saving} aria-busy={saving || undefined}>{t("common.save")}</Button>
      </>}>
      <form id={form} className="space-y-3" onSubmit={event => void submit(event)}>
        <Input ref={search} type="search" autoComplete="off" spellCheck={false} value={query}
          aria-label={t("modelPicker.search")} placeholder={t("modelPicker.search")}
          onChange={event => setQuery(event.target.value)}
          onKeyDown={event => {
            if (event.key !== "Enter" || !text) return;
            // Enter acts on the typed name; only an empty field submits the dialog.
            event.preventDefault();
            if (!names.includes(text)) add();
            else if (!locked(text)) toggle(text);
          }} />
        {text && !names.includes(text) && (
          <Button type="button" variant="ghost" size="sm" onClick={add}>
            <Plus className="h-4 w-4" aria-hidden="true" />{t("modelPicker.add", { name: text })}
          </Button>
        )}
        {failure && (
          <div className="flex items-center justify-between gap-3">
            <p role="alert" className="text-sm text-destructive">{failure}</p>
            <Button type="button" variant="outline" size="sm" onClick={() => void load()}>{t("common.retry")}</Button>
          </div>
        )}
        <fieldset disabled={saving} className="min-w-0">
          <legend className="sr-only">{t("providerSettings.models")}</legend>
          <ul className="divide-y divide-subtle">
            {shown.map(model => {
              const inUse = selected.has(model) && locked(model);
              return (
                <li key={model}>
                  <label className="flex items-center gap-3 py-2 text-sm">
                    <input type="checkbox" checked={selected.has(model)} disabled={inUse}
                      onChange={() => toggle(model)} />
                    <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{model}</span>
                    {inUse && <span className="shrink-0 text-xs text-muted-foreground">{t("modelPicker.inUse")}</span>}
                  </label>
                </li>
              );
            })}
          </ul>
        </fieldset>
        {!result && <p role="status" className="text-sm text-muted-foreground">{t("modelPicker.loading")}</p>}
        {typeof result === "object" && result.ok && !result.models.length && (
          <p className="text-sm text-muted-foreground">{t("modelList.empty")}</p>
        )}
      </form>
      <ErrorNotice error={error} className="mt-3" />
    </Dialog>
  );
}
