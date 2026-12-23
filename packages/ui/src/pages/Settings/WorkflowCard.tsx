import { useId } from "react";
import { object } from "../../components/ProviderDialog/registry";
import { Select } from "../../components/Select/Select";
import { useI18n, type MessageKey } from "../../i18n";
import { WhenLoaded } from "./Pending";
import { SETTINGS_CONTROL_CLASSNAME, SettingsRow, SettingsRows, SettingsSection } from "./SettingsSection";
import { ToggleRow } from "./ToggleRow";
import { UnsavedBadge } from "./UnsavedBadge";
import type { GlobalSettingsState } from "./useGlobalSettings";

/** Pipeline steps new runs use by default (`pipeline.*` booleans of the global configuration). */
const STEPS: { key: string; label: MessageKey }[] = [
  { key: "book_understanding", label: "globalSettings.workflow.bookUnderstanding" },
  { key: "polish", label: "globalSettings.workflow.polish" },
  { key: "review", label: "globalSettings.workflow.review" },
  { key: "review_autofix", label: "globalSettings.workflow.reviewAutofix" },
  { key: "annotation_alignment", label: "globalSettings.workflow.annotation" },
];

/** Accepted range of `pipeline.review_fix_max_rounds`. */
const FIX_ROUNDS = ["0", "1", "2", "3", "4"];

export function WorkflowCard({ settings, disabled }: { settings: GlobalSettingsState; disabled: boolean }) {
  const { t } = useI18n();
  const roundsId = useId();
  const pipeline = object(settings.effective.pipeline);
  const rounds = String(pipeline.review_fix_max_rounds ?? "");
  const changed = STEPS.some(({ key }) => settings.changed(["pipeline", key])) || settings.changed(["pipeline", "review_fix_max_rounds"]);
  return (
    <SettingsSection id="settings-workflow" title={t("globalSettings.workflow.title")} actions={<UnsavedBadge show={changed} />}>
      <WhenLoaded settings={settings}>
        <SettingsRows>
          {STEPS.map(({ key, label }) => (
            <ToggleRow
              key={key}
              label={t(label)}
              checked={Boolean(pipeline[key])}
              disabled={disabled}
              onChange={(checked) => settings.change(["pipeline", key], checked)}
            />
          ))}
          <SettingsRow label={t("globalSettings.workflow.fixRounds")} description={t("globalSettings.workflow.fixRoundsDesc")} htmlFor={roundsId}>
            <Select
              id={roundsId}
              label={t("globalSettings.workflow.fixRounds")}
              className={SETTINGS_CONTROL_CLASSNAME}
              value={rounds}
              disabled={disabled || pipeline.review === false}
              options={[...(FIX_ROUNDS.includes(rounds) ? [] : [{ value: rounds, label: rounds || "—" }]), ...FIX_ROUNDS.map((value) => ({ value, label: value }))]}
              onValueChange={(value) => {
                if (FIX_ROUNDS.includes(value)) settings.change(["pipeline", "review_fix_max_rounds"], Number(value));
              }}
            />
          </SettingsRow>
        </SettingsRows>
      </WhenLoaded>
    </SettingsSection>
  );
}
