import { useRef, useState } from "react";
import { ProviderDialog } from "../../components/ProviderDialog/ProviderDialog";
import { hostedProviders, ProviderLogo } from "../../components/ProviderDialog/ProviderLogo";
import { connectionModels, nextId, object, type Document } from "../../components/ProviderDialog/registry";
import { UiIcon } from "../../components/UiIcon/UiIcon";
import { useI18n } from "../../i18n";
import type { Capabilities } from "../../model/types";
import { platform } from "../../platform";
import { HostBoundary } from "./HostBoundary";
import { WhenLoaded } from "./Pending";
import { SettingsSection } from "./SettingsSection";
import type { GlobalSettingsState } from "./useGlobalSettings";

type Editor = { id: string; creating: boolean };

/**
 * Registered API connections and their models. Web lists each connection with the environment
 * variable its key comes from and never asks for a key; a host with a credential store renders
 * its own list. Both open the same editor dialog, which saves straight to the registry.
 */
export function ProvidersCard({
  settings,
  capabilities,
  blocked,
}: {
  settings: GlobalSettingsState;
  capabilities: Capabilities | undefined;
  /** Other unsaved edits or a write in flight: registry writes would race them. */
  blocked: boolean;
}) {
  const { t } = useI18n();
  const Connections = platform().capabilities.credentials?.Connections;
  const [editor, setEditor] = useState<Editor>();
  const addButton = useRef<HTMLButtonElement>(null);
  const opener = useRef<() => HTMLElement | null>(() => null);
  const saved = settings.saved;
  const llm: Document = object(saved?.effective.llm);
  const providers = object(llm.providers);
  const disabled = !saved || blocked;

  const edit = (id: string, returnFocus: () => HTMLElement | null) => {
    opener.current = returnFocus;
    setEditor({ id, creating: false });
  };
  const add = (
    <button
      ref={addButton}
      type="button"
      className="settings-add-row"
      disabled={disabled}
      onClick={() => {
        opener.current = () => addButton.current;
        setEditor({ id: nextId("provider", Object.keys(providers)), creating: true });
      }}
    >
      <UiIcon name="plus" className="icon--sm" />
      <span>{t("globalSettings.providers.add")}</span>
    </button>
  );

  return (
    <SettingsSection
      id="settings-providers"
      title={t("globalSettings.providers.title")}
      meta={Connections ? undefined : t("globalSettings.providers.envMeta")}
    >
      {saved && blocked && (settings.formDirty || settings.yamlDirty) ? (
        <p className="settings-unavailable">{t("globalSettings.providers.blocked")}</p>
      ) : null}
      {Connections ? (
        <HostBoundary>
          <Connections
            llm={llm}
            revision={saved?.revision ?? 0}
            disabled={disabled}
            defaultModels={capabilities?.default_models ?? {}}
            onSave={settings.saveProvider}
            onRoutes={(routes) => settings.change(["llm", "routes"], routes)}
            onEdit={edit}
            addButton={add}
          />
        </HostBoundary>
      ) : (
        <WhenLoaded settings={settings}>
          {Object.keys(providers).length === 0 ? (
            <p className="settings-provider-empty">{t("globalSettings.providers.empty")}</p>
          ) : (
            <ul className="settings-connections" aria-label={t("globalSettings.providers.listLabel")}>
              {Object.entries(providers).map(([id, raw]) => {
                const provider = object(raw);
                const kind = String(provider.kind ?? "");
                const models = connectionModels(llm, id);
                const env = typeof provider.api_key_env === "string" && provider.api_key_env ? provider.api_key_env : undefined;
                return (
                  <li key={id} className="settings-connection">
                    <ProviderLogo kind={kind} />
                    <div className="settings-connection__text">
                      <span className="settings-connection__name">
                        {id}
                        {kind && kind !== id ? <span className="settings-connection__kind">{hostedProviders[kind] ?? kind}</span> : null}
                      </span>
                      <span className="settings-connection__meta">
                        <span>{t("globalSettings.providers.keyEnvLabel")}</span>
                        {env ? <code className="settings-connection__env">{env}</code> : <span>{t("globalSettings.providers.defaultEnv")}</span>}
                        <span aria-hidden="true">·</span>
                        <span className="text-tabular">{t("globalSettings.provider.modelCount", { count: models.length })}</span>
                      </span>
                      {models.length > 0 ? <span className="settings-connection__models">{models.join(" · ")}</span> : null}
                    </div>
                    <button
                      type="button"
                      className="icon-button"
                      aria-label={t("globalSettings.provider.editTitle", { id })}
                      title={t("globalSettings.provider.editTitle", { id })}
                      disabled={disabled}
                      onClick={(event) => {
                        const button = event.currentTarget;
                        edit(id, () => button);
                      }}
                    >
                      <UiIcon name="edit" className="icon--sm" />
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          {add}
        </WhenLoaded>
      )}

      {editor && saved ? (
        <ProviderDialog
          connection={editor}
          llm={llm}
          revision={saved.revision}
          kinds={capabilities?.providers ?? []}
          defaultModels={capabilities?.default_models}
          returnFocus={() => {
            const target = opener.current();
            return target?.isConnected ? target : addButton.current;
          }}
          onClose={() => setEditor(undefined)}
          onSave={settings.saveProvider}
        />
      ) : null}
    </SettingsSection>
  );
}
