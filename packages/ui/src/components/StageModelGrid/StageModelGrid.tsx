/**
 * Stage-model assignment tiles shared by the global settings page and the project config page:
 * a summary strip with live model counts, then three phase groups (prepare / translate / review),
 * each a dense quiet-tile grid (operation name + mono code above the model control).
 *
 * Props:
 * - `items`: one tile per operation, `{ operation, model, thinking? }`; `model` is the saved
 *   selection (`""` when none), `thinking` the effective thinking level, if any.
 * - `models`: options of the model select, as plain values or `{ value, label }`.
 * - `choices` / `thinkingChoices` (optional): pending local selections by operation, laid over
 *   the item values, for pages that keep their own draft.
 * - `onChoose` (optional): omit it for a read-only grid; tiles then show the model as text.
 * - `thinkingLevels` (optional): levels a model accepts; a tile whose selected model has levels
 *   shows a second select, editable only when `onThinking` is given.
 * - `disabled`: disables every control (saving, an active run, a pending YAML edit).
 * - `emptyText`: shown instead of the grid when there are no items.
 * - `unsetLabel` (optional): adds an empty option shown with this label (a project inherits the
 *   global default); without it an empty selection shows `noModelLabel`.
 */
import { useI18n } from "../../i18n";
import { operationLabel } from "../../i18n/labels";
import { Select, type SelectOption } from "../Select/Select";
import { operationGroup, type StageModelGroupId } from "./stageModels";
import "./StageModelGrid.css";

export { operationGroup } from "./stageModels";

export type StageModelItem = { operation: string; model: string; thinking?: string | null };

export type StageModelGridProps = {
  items: StageModelItem[];
  models: (string | SelectOption)[];
  choices?: Record<string, string>;
  onChoose?: (operation: string, model: string) => void;
  thinkingLevels?: (model: string) => string[];
  thinkingChoices?: Record<string, string>;
  onThinking?: (operation: string, level: string) => void;
  disabled?: boolean;
  emptyText: string;
  unsetLabel?: string;
  noModelLabel?: string;
};

const GROUPS: StageModelGroupId[] = ["prepare", "translation", "review"];

export function StageModelGrid({
  items,
  models,
  choices = {},
  onChoose,
  thinkingLevels,
  thinkingChoices = {},
  onThinking,
  disabled = false,
  emptyText,
  unsetLabel,
  noModelLabel,
}: StageModelGridProps) {
  const { t } = useI18n();
  if (items.length === 0) return <p className="stage-model-empty">{emptyText}</p>;

  const emptyLabel = unsetLabel ?? noModelLabel ?? t("globalSettings.stageModels.noModel");
  const options: SelectOption[] = models.map((model) => (typeof model === "string" ? { value: model, label: model } : model));
  const labelOf = (value: string) => (value === "" ? emptyLabel : options.find((option) => option.value === value)?.label ?? value);
  const valueOf = (item: StageModelItem) => choices[item.operation] ?? item.model;
  const thinkingOf = (item: StageModelItem) => thinkingChoices[item.operation] ?? item.thinking ?? "";
  const optionsFor = (value: string): SelectOption[] => {
    const known = options.some((option) => option.value === value);
    const head = unsetLabel !== undefined || value === "" ? [{ value: "", label: emptyLabel }] : [];
    const current = value !== "" && !known ? [{ value, label: value }] : [];
    return [...head, ...current, ...options];
  };

  const counts = new Map<string, number>();
  for (const item of items) {
    const label = labelOf(valueOf(item));
    counts.set(label, (counts.get(label) ?? 0) + 1);
  }
  const grouped = GROUPS.map((id) => ({
    id,
    label: t(`globalSettings.stageModels.group.${id}`),
    items: items.filter((item) => operationGroup(item.operation) === id),
  })).filter((group) => group.items.length > 0);

  return (
    <div className="stage-model">
      <div className="stage-model-summary" role="group" aria-label={t("globalSettings.stageModels.summary")}>
        <span className="stage-model-summary__label text-tabular">
          {t("globalSettings.stageModels.operations", { count: items.length })}
        </span>
        {Array.from(counts).map(([label, count]) => (
          <span key={label} className="stage-model-chip">
            <span className="stage-model-chip__dot" aria-hidden="true" />
            <span className="stage-model-chip__name" title={label}>{label}</span>
            <span className="stage-model-chip__count text-tabular">{count}</span>
          </span>
        ))}
      </div>

      <div className="stage-model-groups">
        {grouped.map((group, groupIndex) => (
          <section key={group.id} className="stage-model-group" aria-label={t("globalSettings.stageModels.groupLabel", { group: group.label })}>
            <div className="stage-model-group__head">
              <span className="stage-model-group__idx text-tabular">{String(groupIndex + 1).padStart(2, "0")}</span>
              <span className="stage-model-group__title">{group.label}</span>
              <span className="stage-model-group__count text-tabular">{group.items.length}</span>
            </div>
            <div className="stage-model-grid">
              {group.items.map((item) => {
                const value = valueOf(item);
                const label = operationLabel(item.operation, t);
                const levels = value ? thinkingLevels?.(value) ?? [] : [];
                const thinking = thinkingOf(item);
                return (
                  <div key={item.operation} className="stage-model-tile">
                    <div className="stage-model-tile__meta">
                      <span className="stage-model-tile__name" title={label}>{label}</span>
                      <span className="stage-model-tile__code" title={item.operation}>{item.operation}</span>
                    </div>
                    {onChoose ? (
                      <Select
                        label={t("globalSettings.stageModels.modelFor", { operation: label })}
                        className="stage-model-tile__select"
                        value={value}
                        options={optionsFor(value)}
                        disabled={disabled}
                        onValueChange={(next) => onChoose(item.operation, next)}
                      />
                    ) : (
                      <span className="stage-model-tile__value" title={labelOf(value)}>{labelOf(value)}</span>
                    )}
                    {levels.length > 0 ? (
                      onThinking ? (
                        <Select
                          label={t("globalSettings.stageModels.thinkingFor", { operation: label })}
                          className="stage-model-tile__select stage-model-tile__thinking"
                          value={thinking}
                          options={[
                            ...(levels.includes(thinking) ? [] : [{ value: thinking, label: thinking || "—" }]),
                            ...levels.map((level) => ({ value: level, label: level })),
                          ]}
                          disabled={disabled}
                          onValueChange={(next) => onThinking(item.operation, next)}
                        />
                      ) : (
                        <span className="stage-model-tile__value stage-model-tile__thinking">
                          {t("globalSettings.stageModels.thinking")} · {thinking || "—"}
                        </span>
                      )
                    ) : null}
                  </div>
                );
              })}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}
