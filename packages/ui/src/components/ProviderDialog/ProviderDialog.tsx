import { Suspense, useEffect, useId, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import type { GlobalConfig, ModelListResult } from "../../model/types";
import { platform, type ProviderChanges } from "../../platform";
import { SettingsRows } from "../../pages/Settings/SettingsSection";
import { Button } from "../Button/Button";
import { Dialog } from "../Dialog/Dialog";
import { Input } from "../Field/Field";
import { Notice } from "../Notice/Notice";
import { Select } from "../Select/Select";
import { toast } from "../Toast/Toast";
import { UiIcon } from "../UiIcon/UiIcon";
import { restoreFocus } from "./focus";
import { listingFailure } from "./listingFailure";
import { ModelConnectivity } from "./ModelConnectivity";
import {
  deleteConnection,
  isSettingsConflict,
  numbersOf,
  providerChanges,
  providerDocument,
  probeModels,
  rowsFor,
  withKind,
  type FormError,
  type ModelRow,
  type ProviderNumbers,
} from "./providerForm";
import { isConnectionId, isModelReferenced, object, type Document } from "./registry";
import "./ProviderDialog.css";

export type ProviderDialogProps = {
  /** The connection to edit; `creating` opens an empty form under this fresh ID. */
  connection: { id: string; creating: boolean };
  /** The saved `llm` registry and its revision; live, so a retry after a conflict uses the reloaded copy. */
  llm: Document;
  revision: number;
  /** Provider kinds the backend registers (`capabilities.providers`). */
  kinds: string[];
  /** Recommended model per provider kind, shown as the model placeholder. */
  defaultModels?: Record<string, string>;
  /** The control to focus after the dialog closes. */
  returnFocus: () => HTMLElement | null;
  onClose: () => void;
  /** One registry write; resolves with the saved settings. */
  onSave: (changes: ProviderChanges) => Promise<GlobalConfig>;
};

type Listing = { signature: symbol; result?: ModelListResult; error?: unknown };

/**
 * API-connection dialog of the settings page: connection fields, a model list with add/remove
 * rows, an unsaved connectivity check and a footer with delete / cancel / save. Web names the
 * environment variable that holds the key; a host with a credential store renders its own key
 * field instead.
 */
export function ProviderDialog({
  connection,
  llm,
  revision,
  kinds,
  defaultModels = {},
  returnFocus,
  onClose,
  onSave,
}: ProviderDialogProps) {
  const { t } = useI18n();
  const credentials = platform().capabilities.credentials;
  const CredentialField = credentials?.Field;
  const formId = useId();
  const listId = `${formId}-models`;
  const fieldId = (field: string) => `${formId}-${field}`;
  const nameRef = useRef<HTMLInputElement>(null);
  const providers = object(llm.providers);

  // A failed key save after the registry write turns a "create" into an edit of the saved connection.
  const [target, setTarget] = useState(connection);
  const { id, creating } = target;
  const storedConnection = creating ? undefined : id;
  const [name, setName] = useState(id);
  const [provider, setProvider] = useState<Document>(() =>
    creating ? { kind: kinds.includes("openai-compatible") || kinds.length === 0 ? "openai-compatible" : kinds[0] } : object(providers[id]),
  );
  const [numbers, setNumbers] = useState<ProviderNumbers>(() => numbersOf(provider));
  const [rows, setRows] = useState<ModelRow[]>(() => (creating ? [{ key: 0, model: "", params: {} }] : rowsFor(llm, id)));
  const sequence = useRef(rows.length + 1);
  const [edit, setEdit] = useState<string>();
  const [error, setError] = useState<FormError>();
  const [saveError, setSaveError] = useState<ReactNode>();
  const [saving, setSaving] = useState(false);
  const inFlight = useRef(false);

  // Focus the first field once the native dialog is modal; give focus back when it goes away.
  const returnFocusRef = useRef(returnFocus);
  useEffect(() => {
    returnFocusRef.current = returnFocus;
  }, [returnFocus]);
  useEffect(() => {
    nameRef.current?.focus();
    return () => restoreFocus(returnFocusRef.current());
  }, []);

  const kind = String(provider.kind ?? "");
  const kindOptions = [...new Set([kind, ...kinds.filter((item) => item !== "fake")])].filter(Boolean).map((value) => ({ value, label: value }));
  const patchProvider = (patch: Document) => setProvider((current) => ({ ...current, ...patch }));

  // Model listing belongs to the connection settings and the key it was asked with.
  const listSignature = useMemo(() => Symbol(), [kind, provider.base_url, provider.api_key_env, edit]);
  const [listing, setListing] = useState<Listing>();
  const [listingPending, setListingPending] = useState(false);
  const currentListing = listing?.signature === listSignature ? listing : undefined;
  const listed = currentListing?.result?.ok ? currentListing.result.models : undefined;
  const listingError = currentListing
    ? currentListing.result
      ? currentListing.result.ok ? undefined : listingFailure(t, currentListing.result.category)
      : errorMessage(currentListing.error, t)
    : undefined;
  const fetchModels = async () => {
    if (listingPending) return;
    const signature = listSignature;
    setListingPending(true);
    try {
      const result = await api.listRemoteModels({
        connection: storedConnection ?? null,
        provider: providerDocument(provider, numbers, true).provider,
        api_key: edit?.trim() ?? null,
      });
      setListing({ signature, result });
    } catch (failure) {
      setListing({ signature, error: failure });
    } finally {
      setListingPending(false);
    }
  };

  const probeDraft = useMemo(
    () => ({
      connection: storedConnection ?? null,
      draft_id: name,
      provider: providerDocument(provider, numbers, true).provider,
      models: probeModels(rows),
      api_key: edit?.trim() ?? null,
    }),
    [storedConnection, name, provider, numbers, rows, edit],
  );

  const save = async (changes: ProviderChanges | undefined, credential?: string) => {
    if (inFlight.current) return;
    inFlight.current = true;
    setSaving(true);
    setSaveError(undefined);
    try {
      const saved = changes ? await onSave(changes) : undefined;
      if (credentials && credential !== undefined) {
        try {
          await credentials.save(name, credential);
        } catch {
          // The registry may already hold the new or renamed connection: retry the key against it
          // without sending the registry again.
          if (saved) {
            const registry = object(saved.effective.llm);
            const stored = object(object(registry.providers)[name]);
            const savedRows = rowsFor(registry, name);
            setTarget({ id: name, creating: false });
            setProvider(stored);
            setNumbers(numbersOf(stored));
            setRows(savedRows);
            sequence.current = savedRows.length + 1;
          }
          setSaveError(t("settings.credentialsFailed"));
          return;
        }
      }
      toast.success(t("settings.globalSaved"));
      onClose();
    } catch (failure) {
      setSaveError(isSettingsConflict(failure) ? t("globalSettings.conflictReloaded") : errorMessage(failure, t));
    } finally {
      inFlight.current = false;
      setSaving(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (inFlight.current) return;
    const result = providerChanges({ llm, revision, id, creating, name, provider, numbers, rows });
    if (result.error) {
      setError(result.error);
      document.getElementById(fieldId(result.error.field))?.focus();
      return;
    }
    void save(result.changes, edit);
  };

  const close = () => {
    if (!inFlight.current) onClose();
  };
  const errorFor = (field: string) => (error?.field === field ? t(error.message, error.values) : undefined);
  const exampleModel = defaultModels[kind] ?? "deepseek-flash";

  return (
    <Dialog
      open
      title={creating ? t("globalSettings.provider.addTitle") : t("globalSettings.provider.editTitle", { id })}
      onClose={close}
      width={620}
      footer={
        <>
          {!creating ? (
            <Button
              variant="danger-soft"
              size="sm"
              className="provider-delete"
              icon={<UiIcon name="trash" className="icon--sm" />}
              disabled={saving || rows.length > 0}
              title={rows.length > 0 ? t("globalSettings.provider.deleteHint") : undefined}
              onClick={() => void save(deleteConnection(llm, id, revision))}
            >
              {t("globalSettings.provider.delete")}
            </Button>
          ) : null}
          <Button variant="outline" size="sm" disabled={saving} onClick={close}>
            {t("common.cancel")}
          </Button>
          <Button type="submit" form={formId} variant="primary" size="sm" busy={saving} icon={<UiIcon name="save" className="icon--sm" />}>
            {t("globalSettings.provider.save")}
          </Button>
        </>
      }
    >
      <form id={formId} className="provider-form" noValidate onSubmit={submit} onChange={() => setError(undefined)}>
        <fieldset className="provider-fieldset" disabled={saving}>
          <div className="provider-grid provider-grid--two">
            <ProviderField label={t("globalSettings.provider.name")} id={fieldId("provider-name")} error={errorFor("provider-name")} hint={t("registry.invalidId")}>
              <Input
                ref={nameRef}
                id={fieldId("provider-name")}
                value={name}
                autoComplete="off"
                spellCheck={false}
                placeholder={t("globalSettings.provider.namePlaceholder")}
                aria-invalid={errorFor("provider-name") ? true : undefined}
                onChange={(event) => setName(event.target.value)}
              />
            </ProviderField>
            <ProviderField label={t("globalSettings.provider.kind")}>
              <Select
                label={t("globalSettings.provider.kindLabel")}
                value={kind}
                options={kindOptions}
                disabled={saving}
                onValueChange={(next) => {
                  setError(undefined);
                  setProvider((current) => withKind(current, next));
                  // Model options are kind-specific.
                  setRows((current) => current.map((row) => ({ ...row, params: { ...row.params, options: {} } })));
                }}
              />
            </ProviderField>
          </div>

          <div className={CredentialField ? "provider-grid" : "provider-grid provider-grid--two"}>
            <ProviderField label={t("globalSettings.provider.baseUrl")} id={fieldId("provider-base-url")} error={errorFor("provider-base-url")}>
              <Input
                id={fieldId("provider-base-url")}
                type="url"
                value={String(provider.base_url ?? "")}
                spellCheck={false}
                placeholder={kind === "openai-compatible" ? "https://api.example.com/v1" : t("globalSettings.provider.baseUrlDefault")}
                aria-invalid={errorFor("provider-base-url") ? true : undefined}
                onChange={(event) => patchProvider({ base_url: event.target.value || null })}
              />
            </ProviderField>
            {CredentialField ? null : (
              <ProviderField label={t("globalSettings.provider.keyEnv")} id={fieldId("provider-key-env")} hint={t("globalSettings.provider.keyEnvHint")}>
                <Input
                  id={fieldId("provider-key-env")}
                  value={String(provider.api_key_env ?? "")}
                  autoComplete="off"
                  spellCheck={false}
                  placeholder={t("globalSettings.provider.keyEnvPlaceholder")}
                  onChange={(event) => patchProvider({ api_key_env: event.target.value || null })}
                />
              </ProviderField>
            )}
          </div>

          {CredentialField ? (
            <SettingsRows>
              <Suspense fallback={null}>
                <CredentialField connection={id} storedConnection={storedConnection} edit={edit} onEdit={setEdit} />
              </Suspense>
            </SettingsRows>
          ) : null}

          <div className="provider-grid provider-grid--three">
            {(
              [
                ["timeout", t("globalSettings.provider.timeout"), "600"],
                ["max_retries", t("globalSettings.provider.retries"), "4"],
                ["max_concurrency", t("globalSettings.provider.concurrency"), t("globalSettings.provider.concurrencyPlaceholder")],
              ] as const
            ).map(([field, label, placeholder]) => (
              <ProviderField key={field} label={label} id={fieldId(`provider-${field}`)} error={errorFor(`provider-${field}`)}>
                <Input
                  id={fieldId(`provider-${field}`)}
                  inputMode={field === "timeout" ? "decimal" : "numeric"}
                  value={numbers[field]}
                  placeholder={placeholder}
                  aria-invalid={errorFor(`provider-${field}`) ? true : undefined}
                  onChange={(event) => {
                    const value = event.target.value;
                    setNumbers((current) => ({ ...current, [field]: value }));
                  }}
                />
              </ProviderField>
            ))}
          </div>

          <section className="card ov-usage provider-models" aria-labelledby={`${formId}-models-title`}>
            <div className="ov-usage__head">
              <h3 className="card__title" id={`${formId}-models-title`}>{t("globalSettings.provider.models")}</h3>
              <div className="cluster">
                <span className="card__meta text-tabular">{t("globalSettings.provider.modelCount", { count: rows.length })}</span>
                <Button
                  variant="ghost"
                  size="sm"
                  icon={<UiIcon name="refresh" className="icon--sm" />}
                  busy={listingPending}
                  disabled={edit !== undefined && !edit.trim()}
                  onClick={() => void fetchModels()}
                >
                  {t("globalSettings.provider.fetchModels")}
                </Button>
              </div>
            </div>
            <div className="ov-usage__body">
              {listed ? (
                <>
                  <datalist id={listId}>
                    {listed.map((model) => (
                      <option key={model} value={model} />
                    ))}
                  </datalist>
                  <p className="provider-hint" role="status">
                    {listed.length ? t("modelList.count", { count: listed.length }) : t("modelList.empty")}
                  </p>
                </>
              ) : null}
              {listingError ? <p className="provider-error" role="alert">{listingError}</p> : null}
              {rows.length === 0 ? (
                <p className="provider-empty">{t("globalSettings.provider.noModels")}</p>
              ) : (
                <div className="provider-model-list">
                  {rows.map((row, index) => {
                    const inUse = row.original !== undefined && isModelReferenced(llm, row.original);
                    const field = `model-${row.key}`;
                    const message = errorFor(field);
                    return (
                      <div key={row.key} className="provider-model-item">
                        <div className="provider-model-row">
                          <Input
                            id={fieldId(field)}
                            aria-label={t("globalSettings.provider.modelLabel", { index: index + 1 })}
                            aria-invalid={message ? true : undefined}
                            aria-describedby={message ? `${fieldId(field)}-error` : undefined}
                            list={listed ? listId : undefined}
                            autoComplete="off"
                            spellCheck={false}
                            value={row.model}
                            placeholder={t("globalSettings.provider.modelPlaceholder", { example: exampleModel })}
                            onChange={(event) => {
                              const model = event.target.value;
                              setRows((current) => current.map((item) => (item.key === row.key ? { ...item, model } : item)));
                            }}
                          />
                          <button
                            type="button"
                            className="icon-button"
                            disabled={inUse}
                            aria-label={t("globalSettings.provider.removeModel", { index: index + 1 })}
                            title={inUse ? t("globalSettings.provider.modelInUse") : undefined}
                            onClick={() => {
                              setRows((current) => current.filter((item) => item.key !== row.key));
                              document.getElementById(fieldId("add-model"))?.focus();
                            }}
                          >
                            <UiIcon name="trash" className="icon--sm" />
                          </button>
                        </div>
                        {message ? <p className="provider-error" id={`${fieldId(field)}-error`} role="alert">{message}</p> : null}
                      </div>
                    );
                  })}
                </div>
              )}
              <button
                type="button"
                id={fieldId("add-model")}
                className="provider-add-model"
                onClick={() => {
                  const key = sequence.current++;
                  setRows((current) => [...current, { key, model: "", params: {} }]);
                  requestAnimationFrame(() => document.getElementById(fieldId(`model-${key}`))?.focus());
                }}
              >
                <UiIcon name="plus" className="icon--sm" />
                <span>{t("globalSettings.provider.addModel")}</span>
              </button>
            </div>
          </section>

          <ModelConnectivity draft={probeDraft} disabled={saving || !isConnectionId(name)} />
        </fieldset>
      </form>
      {saveError ? <Notice>{saveError}</Notice> : null}
    </Dialog>
  );
}

/** Small label-over-control field of the dialog grid. */
function ProviderField({
  label,
  id,
  hint,
  error,
  children,
}: {
  label: string;
  id?: string;
  hint?: string;
  error?: string;
  children: ReactNode;
}) {
  return (
    <div className="provider-field">
      {id ? (
        <label className="provider-field__label" htmlFor={id}>{label}</label>
      ) : (
        <span className="provider-field__label">{label}</span>
      )}
      {children}
      {error ? (
        <span className="provider-error" role="alert">{error}</span>
      ) : hint ? (
        <span className="provider-hint">{hint}</span>
      ) : null}
    </div>
  );
}
