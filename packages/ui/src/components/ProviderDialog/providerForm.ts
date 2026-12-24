/** Pure state of the provider dialog: form fields in, one registry write (or a field error) out. */
import type { MessageKey } from "../../i18n";
import { isErrorEnvelope } from "../../lib/error-codes";
import type { ProviderChanges } from "../../platform";
import { isConnectionId, object, splitModelRef, type Document, type Renames } from "./registry";

export type ModelRow = { key: number; original?: string; model: string; params: Document };

/** Numeric connection fields as typed; blank means the provider default. */
export type ProviderNumbers = { timeout: string; max_retries: string; max_concurrency: string };

export type FormError = { field: string; message: MessageKey; values?: Record<string, string> };

export function rowsFor(llm: Document, connection: string): ModelRow[] {
  return Object.entries(object(llm.models))
    .filter(([ref]) => splitModelRef(ref).provider === connection)
    .map(([ref, raw], key) => ({ key, original: ref, model: splitModelRef(ref).model, params: object(raw) }));
}

const text = (value: unknown) => (typeof value === "number" && Number.isFinite(value) ? String(value) : "");

export function numbersOf(provider: Document): ProviderNumbers {
  return { timeout: text(provider.timeout), max_retries: text(provider.max_retries), max_concurrency: text(provider.max_concurrency) };
}

/** Changing the provider kind keeps only the transport limits; URL, key variable and model options are kind-specific. */
export function withKind(provider: Document, kind: string): Document {
  const { timeout, max_retries, max_concurrency, quota_group } = provider;
  return { kind, base_url: null, api_key_env: null, timeout, max_retries, max_concurrency, quota_group };
}

/**
 * The connection as it would be saved. Invalid numbers are reported with the field they came
 * from; `lenient` drops them instead, for a connectivity probe of a half-typed form.
 */
export function providerDocument(
  provider: Document,
  numbers: ProviderNumbers,
  lenient = false,
): { provider: Document; error?: FormError } {
  const next: Document = { ...provider };
  const parsed: [keyof ProviderNumbers, (value: number) => boolean, boolean][] = [
    ["timeout", (value) => value > 0, false],
    ["max_retries", (value) => Number.isInteger(value) && value >= 0, false],
    ["max_concurrency", (value) => Number.isInteger(value) && value > 0, true],
  ];
  for (const [field, valid, nullable] of parsed) {
    const raw = numbers[field].trim();
    if (!raw) {
      if (nullable) next[field] = null;
      else delete next[field];
      continue;
    }
    const value = Number(raw);
    if (Number.isFinite(value) && valid(value)) next[field] = value;
    else if (lenient) delete next[field];
    else return { provider: next, error: { field: `provider-${field}`, message: "globalSettings.provider.invalidNumber" } };
  }
  return { provider: next };
}

export type ProviderForm = {
  llm: Document;
  revision: number;
  /** The connection the dialog opened on and whether it exists yet. */
  id: string;
  creating: boolean;
  name: string;
  provider: Document;
  numbers: ProviderNumbers;
  rows: ModelRow[];
};

/**
 * Validate the form and describe the registry write. `changes` is undefined when nothing in the
 * registry changed (a Desktop dialog may still have a credential to save).
 */
export function providerChanges(form: ProviderForm): { changes?: ProviderChanges; error?: FormError } {
  const { llm, revision, id, creating, name, rows } = form;
  const providers = object(llm.providers);
  const models = object(llm.models);
  if (!isConnectionId(name)) return { error: { field: "provider-name", message: "registry.invalidId" } };
  if (name !== id && Object.hasOwn(providers, name)) return { error: { field: "provider-name", message: "registry.duplicateId" } };
  const built = providerDocument(form.provider, form.numbers);
  if (built.error) return { error: built.error };
  const provider = built.provider;
  if (provider.kind === "openai-compatible" && !String(provider.base_url ?? "").trim()) {
    return { error: { field: "provider-base-url", message: "globalSettings.provider.baseUrlRequired" } };
  }

  const registered: Document = Object.fromEntries(Object.entries(models).filter(([ref]) => splitModelRef(ref).provider !== id));
  const renames: Renames = {};
  for (const row of rows) {
    const model = row.model.trim();
    if (!model) return { error: { field: `model-${row.key}`, message: "providerSettings.modelRequired" } };
    const ref = `${name}/${model}`;
    if (Object.hasOwn(registered, ref)) {
      return { error: { field: `model-${row.key}`, message: "providerSettings.duplicateModel", values: { ref } } };
    }
    registered[ref] = row.params;
    if (row.original && ref !== row.original) renames[row.original] = ref;
  }

  const unchanged =
    !creating &&
    name === id &&
    sameJson(provider, providers[id]) &&
    sameJson(registered, models);
  if (unchanged) return {};

  const connections = { ...providers };
  if (name !== id) delete connections[id];
  return {
    changes: {
      llm: { ...llm, preset: null, providers: { ...connections, [name]: provider }, models: registered },
      models: renames,
      provider: !creating && id !== name ? { from: id, to: name } : undefined,
      revision,
    },
  };
}

/** Remove a connection that no longer has models. */
export function deleteConnection(llm: Document, id: string, revision: number): ProviderChanges {
  const providers = { ...object(llm.providers) };
  delete providers[id];
  const models = Object.fromEntries(Object.entries(object(llm.models)).filter(([ref]) => splitModelRef(ref).provider !== id));
  return { llm: { ...llm, preset: null, providers, models }, models: {}, revision };
}

/** Model names of the current rows, for a probe of the unsaved connection. */
export function probeModels(rows: ModelRow[]): Record<string, Document> {
  return Object.fromEntries(rows.filter((row) => row.model.trim()).map((row) => [row.model.trim(), row.params]));
}

function sameJson(a: unknown, b: unknown) {
  return JSON.stringify(sortKeys(a)) === JSON.stringify(sortKeys(b));
}

function sortKeys(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(sortKeys);
  if (!value || typeof value !== "object") return value;
  return Object.fromEntries(Object.keys(value).sort().map((key) => [key, sortKeys((value as Document)[key])]));
}

/** The backend refused a write made against an older settings revision. */
export function isSettingsConflict(error: unknown) {
  return isErrorEnvelope(error) && error.code === "settings_conflict";
}
