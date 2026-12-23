import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@wenyi/ui/api";
import {
  errorMessage, hostedProviders, listingFailure, ModelPicker, nextId, object, ProviderLogo, splitModelRef,
} from "@wenyi/ui/connections";
import { useI18n } from "@wenyi/ui/i18n";
import type { ConnectionListProps } from "@wenyi/ui/platform";
import { Button, Input, Notice, UiIcon } from "@wenyi/ui/primitives";
import { SettingsGroupHeader } from "@wenyi/ui/settings";
import { toast } from "@wenyi/ui/toast";
import { credentialQuery, saveCredential, type CredentialStatus } from "./credentials";
import { useDesktopI18n } from "./i18n";
import { openProviderConsole } from "./providerConsole";
import { guardCredentialWrite, updateCredentialSafety } from "./updateSafety";

type Connection = { id: string; kind: string; saved: boolean };

const modelsOf = (llm: ConnectionListProps["llm"], connection: string) =>
  Object.keys(object(llm.models)).map(splitModelRef)
    .filter(ref => ref.provider === connection).map(ref => ref.model);

/** The "press Enter" mark on the key field's submit key. */
function EnterMark() {
  return (
    <svg className="icon icon--sm" viewBox="0 0 24 24" aria-hidden="true" focusable="false"
      stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" fill="none">
      <path d="m9 10-5 5 5 5" />
      <path d="M20 4v7a4 4 0 0 1-4 4H4" />
    </svg>
  );
}

/**
 * Connections on a host that keeps API keys itself: hosted services take a key in
 * their own row, everything else goes through the full editor.
 */
export function ProviderConnections(props: ConnectionListProps) {
  const { llm, disabled, addButton } = props;
  const { t } = useDesktopI18n();
  const { t: shared } = useI18n();
  const credentials = useQuery(credentialQuery);
  // Rereading after a failure goes back to pending; rows already shown must not
  // disappear under the user's cursor.
  const [revealed, setRevealed] = useState(false);
  if (!revealed && !credentials.isPending) setRevealed(true);
  // One key is checked and saved at a time: each save builds on the last revision.
  const [saving, setSaving] = useState(false);
  const [latest, setLatest] = useState<string>();
  const providers = object(llm.providers);
  const connections = Object.entries(providers)
    .map(([id, raw]) => ({ id, kind: String(object(raw).kind), saved: true }));
  const hosted = Object.keys(hostedProviders).flatMap((kind): Connection[] => {
    const existing = connections.filter(connection => connection.kind === kind);
    if (existing.length) return existing;
    const id = Object.hasOwn(providers, kind) ? nextId(kind, Object.keys(providers)) : kind;
    return [{ id, kind, saved: false }];
  });
  const custom = connections.filter(({ kind }) => !Object.hasOwn(hostedProviders, kind));
  const statusOf = (id: string) => credentials.data?.[id];
  const rows = (list: Connection[]) => list.map(connection => (
    <ConnectionRow key={connection.id} {...props} connection={connection}
      status={connection.saved ? statusOf(connection.id) : undefined}
      loading={connection.saved && !revealed}
      saving={saving} onSaving={setSaving} onSaved={setLatest} />
  ));
  return (
    <div className="connection-list">
      <div className="connection-group">
        <h3 className="sr-only">{t("connections.hosted")}</h3>
        {credentials.error && (
          <Notice>
            <span>{errorMessage(credentials.error, shared)}</span>{" "}
            <Button size="sm" variant="ghost" busy={credentials.isFetching}
              onClick={() => void credentials.refetch()}>{t("credentials.refresh")}</Button>
          </Notice>
        )}
        <StaleStages {...props} disabled={disabled || saving} statuses={credentials.data} latest={latest} />
        <div className="connection-rows">{rows(hosted)}</div>
      </div>
      <div className="connection-group">
        <SettingsGroupHeader actions={addButton}>{t("connections.custom")}</SettingsGroupHeader>
        <div className="connection-rows">
          {custom.length ? rows(custom)
            : <p className="settings-provider-empty">{t("connections.customHelp")}</p>}
        </div>
      </div>
    </div>
  );
}

/** Offer one switch when stages still point at connections that cannot be used. */
function StaleStages({ llm, disabled, onRoutes, statuses, latest }: ConnectionListProps & {
  statuses?: Record<string, CredentialStatus>;
  latest?: string;
}) {
  const { t } = useDesktopI18n();
  if (!statuses) return null;
  // A connection whose state is unknown is never reported as unusable.
  const usable = (id: string) => !statuses[id] || statuses[id].available || !statuses[id].requires_key;
  const routes = Object.entries(object(llm.routes)).map(([stage, raw]) => ({ stage, route: object(raw) }));
  const stale = routes.filter(({ route }) => !usable(splitModelRef(String(route.model)).provider));
  const models = Object.keys(object(llm.models)).filter(ref => usable(splitModelRef(ref).provider));
  const target = models.find(ref => splitModelRef(ref).provider === latest) ?? models[0];
  if (!stale.length || !target) return null;
  const names = [...new Set(stale.map(({ route }) => splitModelRef(String(route.model)).provider))]
    .map(id => hostedProviders[id] ?? id).join(", ");
  return (
    <div className="connection-stale">
      <UiIcon name="alert" className="icon--sm" />
      <p role="status" className="connection-stale__text">
        {t("connections.staleStages", { count: stale.length, names })}
      </p>
      <Button size="sm" disabled={disabled} onClick={() => {
        // The notice disappears with the switch; leave focus on the connection now in use.
        document.getElementById(`connection-toggle-${splitModelRef(target).provider}`)?.focus();
        onRoutes({
          ...object(llm.routes),
          ...Object.fromEntries(stale.map(({ stage, route }) => [stage, {
            ...route,
            model: target,
            // Effort levels belong to the previous model.
            thinking: null,
            ...(Array.isArray(route.fallbacks)
              ? { fallbacks: route.fallbacks.filter(ref => ref !== target) } : {}),
          }])),
        });
      }}>{t("connections.useModel", { model: splitModelRef(target).model })}</Button>
    </div>
  );
}

function ConnectionRow({
  connection: { id, kind, saved }, llm, revision, disabled, defaultModels, onSave, onEdit,
  status, loading, saving, onSaving, onSaved,
}: ConnectionListProps & {
  connection: Connection;
  status?: CredentialStatus;
  loading: boolean;
  saving: boolean;
  onSaving: (saving: boolean) => void;
  onSaved: (connection: string) => void;
}) {
  const { t } = useDesktopI18n();
  const { t: shared } = useI18n();
  const queryClient = useQueryClient();
  const field = useId();
  const row = useRef<HTMLDivElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const editButton = useRef<HTMLButtonElement>(null);
  const replaceButton = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [key, setKey] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string>();
  const [unverified, setUnverified] = useState<string>();
  const [replacing, setReplacing] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [picker, setPicker] = useState<{ listing?: string[] }>();
  // Where focus goes once the control that held it has been replaced.
  const [focus, setFocus] = useState<"toggle" | "replace" | "input">();
  const name = hostedProviders[kind];
  const label = name === undefined || id === kind ? name ?? id : `${name} (${id})`;
  const provider = object(object(llm.providers)[id]);
  const models = modelsOf(llm, id);
  const ready = name === undefined || !!status?.available;
  // A key being saved keeps its field even after the new connection is registered.
  const entering = pending || replacing || (!ready && !loading);
  const open = expanded && ready && !entering;
  const typed = key !== "";
  useEffect(() => {
    const draft = Symbol("connection-key");
    updateCredentialSafety(draft, typed);
    return () => updateCredentialSafety(draft, false);
  }, [typed]);
  useEffect(() => {
    if (!focus) return;
    ({ toggle, replace: replaceButton, input })[focus].current?.focus();
    setFocus(undefined);
  }, [focus]);
  const cancel = () => {
    setReplacing(false);
    setKey("");
    setError(undefined);
    setFocus("replace");
  };
  // A check outlives the row when the user leaves the page; its failure must still be seen.
  const fail = (message: string) =>
    row.current ? setError(message) : toast.error(`${label}: ${message}`);
  const connect = async (secret: string) => {
    const draft = saved ? provider : { kind };
    const result = await api.listRemoteModels({ connection: saved ? id : null, provider: draft, api_key: secret });
    if (result.category === "authentication_failed") return fail(t("connections.rejected"));
    // Only a rejected key is refused: an unreachable list does not make it wrong.
    const reason = result.ok ? undefined : listingFailure(shared, result.category);
    const model = models.length ? undefined : defaultModels[kind];
    if (!saved || model) {
      await onSave({
        llm: {
          ...llm,
          preset: null,
          providers: saved ? llm.providers : { ...object(llm.providers), [id]: draft },
          models: { ...object(llm.models), ...(model ? { [`${id}/${model}`]: {} } : {}) },
        },
        models: {},
        revision,
      });
    }
    try {
      await saveCredential(queryClient, id, secret);
    } catch {
      // The connection may already be registered; Enter then writes only the key.
      return fail(t("connections.saveFailed"));
    }
    setKey("");
    setReplacing(false);
    setUnverified(reason);
    onSaved(id);
    const choose = !models.length && !model;
    if (choose || reason) setExpanded(true);
    // Never pull focus out of a field the user has already moved on to.
    if (document.activeElement !== document.body && !row.current?.contains(document.activeElement)) return;
    if (choose && result.models.length) setPicker({ listing: result.models });
    else setFocus("toggle");
  };
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const secret = key.trim();
    if (!secret || saving || disabled) return;
    setPending(true);
    onSaving(true);
    setError(undefined);
    setUnverified(undefined);
    try {
      // Called directly so the key never enters the mutation cache.
      await guardCredentialWrite(() => connect(secret));
    } catch (failure) {
      fail(errorMessage(failure, shared));
    } finally {
      setPending(false);
      onSaving(false);
    }
  };
  const openConsole = () => openProviderConsole(kind).catch(() => toast.error(t("connections.openFailed")));
  const editLabel = shared("providerSettings.editProvider", { id });
  const edit = (
    <button ref={editButton} type="button" className="icon-button" disabled={disabled}
      aria-label={editLabel} title={editLabel}
      onClick={() => onEdit(id, () => editButton.current ?? toggle.current)}>
      <UiIcon name="edit" className="icon--sm" />
    </button>
  );
  const summary = name === undefined && provider.base_url ? String(provider.base_url)
    : models.length > 1 ? t("connections.modelCount", { count: models.length })
      : models[0] ?? t("connections.noModels");
  const note = unverified ? t("connections.unverified", { reason: unverified })
    : status?.mode === "environment" && status.available
      ? t("connections.environment", { name: status.environment || "" })
      : status?.storage === "session" ? t("credentials.sessionHelp") : undefined;
  const errorId = `${field}-error`;
  return (
    <div ref={row} role="group" aria-labelledby={`${field}-name`} className="connection-row"
      data-open={open ? "true" : undefined}>
      <div className="connection-row__head">
        <div className="connection-row__name">
          <ProviderLogo kind={kind} />
          <h4 id={`${field}-name`} className="connection-row__title">{label}</h4>
          {entering && name !== undefined && !provider.base_url && (
            <button type="button" className="connection-row__link"
              aria-label={`${t("connections.getKey")}: ${name}`} onClick={() => void openConsole()}>
              {t("connections.getKey")}<UiIcon name="external" className="icon--sm" />
            </button>
          )}
          {entering && saved && !replacing && !pending && edit}
        </div>
        {entering ? (
          <div className="connection-row__entry">
            <p role="status" className="desktop-hint">{pending && t("connections.verifying")}</p>
            <form className="connection-key" onSubmit={event => void submit(event)}>
              <div className="connection-key__field">
                <Input ref={input} type="password" autoComplete="off" spellCheck={false}
                  className="connection-key__input"
                  aria-label={t("connections.keyOf", { name: label })} placeholder={t("connections.paste")}
                  value={key} readOnly={pending} disabled={disabled && !saving}
                  aria-invalid={error ? true : undefined} aria-describedby={error ? errorId : undefined}
                  aria-busy={pending || undefined}
                  onChange={event => { setKey(event.target.value); setError(undefined); }}
                  onKeyDown={event => { if (event.key === "Escape" && replacing && !pending) cancel(); }} />
                {key.trim() && (
                  <button type="submit" className="icon-button connection-key__submit"
                    disabled={saving || disabled} aria-busy={pending || undefined}
                    aria-label={t("connections.saveKey", { name: label })}>
                    <EnterMark />
                  </button>
                )}
              </div>
              {error && <span id={errorId} role="alert" className="connection-key__error">{error}</span>}
            </form>
            {replacing && (
              <Button size="sm" variant="ghost" disabled={pending} onClick={cancel}>
                {t("connections.cancel")}
              </Button>
            )}
          </div>
        ) : ready && (
          <button ref={toggle} type="button" id={`connection-toggle-${id}`} className="connection-row__toggle"
            aria-expanded={open} aria-controls={open ? `${field}-panel` : undefined}
            aria-labelledby={`${field}-name ${field}-state`}
            onClick={() => setExpanded(!open)}>
            <span id={`${field}-state`} className="connection-row__state">
              <span className="connection-row__summary">{summary}</span>
              {name !== undefined && (
                <span className="connection-row__configured">
                  <UiIcon name="check" className="icon--sm" />{t("connections.configured")}
                </span>
              )}
            </span>
            <UiIcon name="chevron-down" className="icon--sm connection-row__chevron" />
          </button>
        )}
      </div>
      {open && (
        <div id={`${field}-panel`} className="connection-row__panel">
          <div className="connection-row__panel-head">
            <ul className="connection-row__models">
              {models.map(model => <li key={model} className="connection-row__model">{model}</li>)}
            </ul>
            <div className="connection-row__actions">
              {name !== undefined && (
                // A plain recipe button: focus returns here when a replacement is canceled.
                <button ref={replaceButton} type="button" className="button button--ghost button--sm"
                  disabled={disabled} onClick={() => { setReplacing(true); setFocus("input"); }}>
                  {t("connections.replaceKey")}
                </button>
              )}
              <Button size="sm" disabled={disabled} onClick={() => setPicker({})}>
                {t("connections.chooseModels")}
              </Button>
              {edit}
            </div>
          </div>
          {note && <p role="status" className="desktop-hint">{note}</p>}
        </div>
      )}
      {picker && (
        <ModelPicker connection={id} name={label} llm={llm} listing={picker.listing}
          returnFocus={() => toggle.current} onClose={() => setPicker(undefined)}
          onSave={registered => onSave({ llm: { ...llm, preset: null, models: registered }, models: {}, revision })} />
      )}
    </div>
  );
}
