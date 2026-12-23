import { StageModelGrid } from "../../components/StageModelGrid/StageModelGrid";
import { useI18n } from "../../i18n";
import type { ProjectConfig } from "../../model/types";
import { routeModel, routeThinking, thinkingLevels, withRouteModel, withRouteThinking } from "./configDocument";
import { ConfigCard, openGlobalSettings } from "./ConfigParts";
import type { ConfigEditor } from "./useConfigEditor";

/**
 * Which registered model (and thinking level, where the model offers one) each operation of this
 * project routes to: `llm.routes.<operation>`. Models are registered in global settings.
 */
export function StageModelsCard({ config, editor, disabled }: { config: ProjectConfig; editor: ConfigEditor; disabled: boolean }) {
  const { t } = useI18n();
  const registered = config.registered_models;
  const models = Object.entries(registered).map(([ref, model]) => ({ value: ref, label: `${model.provider} / ${model.model}` }));
  // The saved routes give the registry order; the draft gives the current choice.
  const items = config.routes.map((route) => {
    const operation = String(route.operation ?? "");
    return {
      operation,
      model: routeModel(editor.effective, operation) || String(route.profile ?? ""),
      thinking: routeThinking(editor.effective, operation, registered) || null,
    };
  });
  return (
    <ConfigCard
      title={t("projectConfig.stageModels")}
      meta={items.length > 0 ? t("projectConfig.operationCount", { count: items.length }) : undefined}
    >
      <StageModelGrid
        items={items}
        models={models}
        disabled={disabled}
        onChoose={(operation, model) => editor.change(withRouteModel(editor.effective, operation, model, registered))}
        thinkingLevels={(model) => thinkingLevels(registered, model)}
        onThinking={(operation, level) => editor.change(withRouteThinking(editor.effective, operation, level))}
        emptyText={t("projectConfig.noRoutes")}
        noModelLabel={t("projectConfig.noModel")}
      />
      {models.length === 0 ? (
        <p className="config-empty">
          {t("projectConfig.noRegisteredModels")}{" "}
          <button type="button" className="link" onClick={openGlobalSettings}>
            {t("projectConfig.manageModels")}
          </button>
        </p>
      ) : null}
    </ConfigCard>
  );
}
