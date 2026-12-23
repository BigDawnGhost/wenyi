import { object, modelRefLabel } from "../../components/ProviderDialog/registry";
import { StageModelGrid } from "../../components/StageModelGrid/StageModelGrid";
import { routeThinking, routeWithModel, thinkingLevels } from "../../components/StageModelGrid/stageModels";
import { useI18n } from "../../i18n";
import type { Capabilities } from "../../model/types";
import { WhenLoaded } from "./Pending";
import { SettingsSection } from "./SettingsSection";
import { UnsavedBadge } from "./UnsavedBadge";
import type { GlobalSettingsState } from "./useGlobalSettings";

/**
 * Global model per operation (`llm.routes`). Operations come from the backend's registered
 * operations, choices from the registered models, thinking levels from what each model accepts.
 */
export function StageModelsCard({
  settings,
  capabilities,
  capabilitiesFailed,
  disabled,
}: {
  settings: GlobalSettingsState;
  capabilities: Capabilities | undefined;
  /** The operation list could not be read; the page shows the error and a retry. */
  capabilitiesFailed: boolean;
  disabled: boolean;
}) {
  const { t } = useI18n();
  const registered = settings.saved?.registered_models;
  const llm = object(settings.effective.llm);
  const routes = object(llm.routes);
  const refs = Object.keys(object(llm.models));
  const items = (capabilities?.operations ?? []).map(({ id }) => {
    const route = object(routes[id]);
    return { operation: id, model: typeof route.model === "string" ? route.model : "", thinking: routeThinking(route, registered) };
  });
  return (
    <SettingsSection
      id="settings-stage-models"
      title={t("globalSettings.stageModels.title")}
      meta={t("globalSettings.globalDefault")}
      actions={<UnsavedBadge show={settings.changed(["llm", "routes"])} />}
    >
      <WhenLoaded settings={settings}>
        {refs.length === 0 ? <p className="settings-unavailable">{t("globalSettings.stageModels.noModels")}</p> : null}
        {capabilities ? (
          <StageModelGrid
            items={items}
            models={refs.map((ref) => ({ value: ref, label: modelRefLabel(ref) }))}
            disabled={disabled}
            thinkingLevels={(ref) => thinkingLevels(registered, ref)}
            onChoose={(operation, model) => {
              // Every operation needs a route in the global configuration; there is no "unset".
              if (!model) return;
              settings.change(["llm", "routes", operation], routeWithModel(object(routes[operation]), model, thinkingLevels(registered, model)));
            }}
            onThinking={(operation, level) => settings.change(["llm", "routes", operation], { ...object(routes[operation]), thinking: level })}
            emptyText={t("globalSettings.stageModels.empty")}
          />
        ) : (
          <p className="settings-unavailable" role={capabilitiesFailed ? undefined : "status"}>
            {t(capabilitiesFailed ? "globalSettings.loadFailed" : "globalSettings.loading")}
          </p>
        )}
      </WhenLoaded>
    </SettingsSection>
  );
}
