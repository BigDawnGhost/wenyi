import { useI18n, type MessageKey } from "../../i18n";
import { UiIcon, type IconName } from "../UiIcon/UiIcon";
import "./ConfigTools.css";

/** One key's state. A disabled key stays focusable (aria-disabled) and explains itself in its title. */
export type ConfigToolState = {
  onPress: () => void;
  /** Why the key does nothing right now; leaving it out enables the key. */
  disabledReason?: string;
  /** The key's request is in flight: repeat presses are ignored. */
  busy?: boolean;
};

const KEYS: { id: "discard" | "check" | "save"; label: MessageKey; icon: IconName }[] = [
  { id: "discard", label: "projectConfig.tools.discard", icon: "undo" },
  { id: "check", label: "projectConfig.tools.check", icon: "zap" },
  { id: "save", label: "projectConfig.tools.save", icon: "save" },
];

/**
 * Three floating raised keys on the right edge of the config view, matching ProgressTools /
 * ReaderTools: revert, check models and save stay reachable at any scroll position.
 */
export function ConfigTools({ discard, check, save }: Record<"discard" | "check" | "save", ConfigToolState>) {
  const { t } = useI18n();
  const states = { discard, check, save };
  return (
    <div className="config-tools" role="toolbar" aria-orientation="vertical" aria-label={t("projectConfig.tools.label")}>
      {KEYS.map((key) => {
        const state = states[key.id];
        const label = t(key.label);
        const disabled = state.disabledReason !== undefined;
        return (
          <button
            key={key.id}
            type="button"
            className="config-tool bevel"
            aria-label={label}
            aria-disabled={disabled || undefined}
            aria-busy={state.busy || undefined}
            title={state.disabledReason ? `${label} · ${state.disabledReason}` : label}
            onClick={() => {
              if (!disabled && !state.busy) state.onPress();
            }}
          >
            <UiIcon name={state.busy ? "spinner" : key.icon} className={state.busy ? "config-tool__spin" : undefined} />
          </button>
        );
      })}
    </div>
  );
}
