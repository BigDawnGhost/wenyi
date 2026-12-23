import { useRef } from "react";
import { Button } from "../../components/Button/Button";
import { UiIcon } from "../../components/UiIcon/UiIcon";
import { useI18n } from "../../i18n";
import type { GlobalSettingsState } from "./useGlobalSettings";

/**
 * Sticky bar at the foot of the settings page while the cards hold unsaved changes. A failed
 * save keeps the changes and shows why, so the same bar retries. When the bar goes away with
 * focus inside it, `onDone` moves focus somewhere stable.
 */
export function SaveBar({ settings, disabled, onDone }: { settings: GlobalSettingsState; disabled: boolean; onDone: () => void }) {
  const { t } = useI18n();
  const bar = useRef<HTMLDivElement>(null);
  if (!settings.formDirty) return null;
  const failure = settings.failure?.scope === "form" ? settings.failure.message : undefined;
  const run = (action: () => Promise<boolean> | void) => async () => {
    const hadFocus = !!bar.current?.contains(document.activeElement);
    const done = await action();
    if (hadFocus && done !== false) onDone();
  };
  return (
    <div ref={bar} className="settings-savebar" role="region" aria-label={t("globalSettings.saveBar.label")}>
      <div className="settings-savebar__text">
        <span className="settings-savebar__count">{t("globalSettings.saveBar.count", { count: settings.changeCount })}</span>
        {failure ? <span className="settings-savebar__error" role="alert">{failure}</span> : null}
      </div>
      <Button variant="outline" size="sm" disabled={settings.pending !== undefined} onClick={run(settings.discardForm)}>
        {t("globalSettings.discard")}
      </Button>
      <Button
        variant="primary"
        size="sm"
        icon={<UiIcon name="save" className="icon--sm" />}
        busy={settings.pending === "form"}
        disabled={disabled}
        onClick={run(settings.saveForm)}
      >
        {t("globalSettings.save")}
      </Button>
    </div>
  );
}
