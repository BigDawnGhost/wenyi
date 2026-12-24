import { useI18n } from "../../i18n";
import { UiIcon } from "../UiIcon/UiIcon";
import "./ConfigTools.css";

export type ConfigToolsProps = {
  onCheck: () => void;
  /** The check is in flight: repeat presses are ignored. */
  checking: boolean;
  /** Why the check cannot run right now; the key stays focusable and says so in its title. */
  disabledReason?: string;
};

/**
 * Floating raised key on the right edge of the config view, matching ProgressTools / ReaderTools:
 * the model check stays reachable at any scroll position. Settings save themselves.
 */
export function ConfigTools({ onCheck, checking, disabledReason }: ConfigToolsProps) {
  const { t } = useI18n();
  const label = t("projectConfig.tools.check");
  const disabled = disabledReason !== undefined;
  return (
    <div className="config-tools" role="toolbar" aria-orientation="vertical" aria-label={t("projectConfig.tools.label")}>
      <button
        type="button"
        className="config-tool bevel"
        aria-label={label}
        aria-disabled={disabled || undefined}
        aria-busy={checking || undefined}
        title={disabled ? `${label} · ${disabledReason}` : label}
        onClick={() => {
          if (!disabled && !checking) onCheck();
        }}
      >
        <UiIcon name={checking ? "spinner" : "zap"} className={checking ? "config-tool__spin" : undefined} />
      </button>
    </div>
  );
}
