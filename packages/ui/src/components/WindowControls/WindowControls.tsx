import { useEffect, useState } from "react";
import { useI18n } from "../../i18n";
import { platform } from "../../platform";
import { UiIcon } from "../UiIcon/UiIcon";
import "./WindowControls.css";

/** Native window chrome of the host, or undefined in a browser tab that has none. */
function windowServices() {
  return platform().capabilities.window;
}

/** Toggles maximize/restore of the host window; resolves to the new state, or null without one. */
async function toggleMaximizeWindow(): Promise<boolean | null> {
  const services = windowServices();
  if (!services) return null;
  try {
    await services.toggleMaximize();
    return await services.isMaximized();
  } catch {
    return null;
  }
}

/**
 * Minimize / maximize-restore / close keys for the custom frameless titlebar. Anchored to the
 * top-right corner with fixed positioning so resizing the window never reflows or shakes them.
 * Hosts without native window chrome (the Web app) render no keys at all.
 */
export function WindowControls() {
  const { t } = useI18n();
  const services = windowServices();
  const [maximized, setMaximized] = useState(false);

  useEffect(() => {
    if (!services) return;
    let disposed = false;
    const sync = () => {
      services
        .isMaximized()
        .then((next) => {
          if (!disposed) setMaximized(next);
        })
        .catch(() => {});
    };
    sync();
    const unsubscribe = services.onResized(sync);
    return () => {
      disposed = true;
      unsubscribe();
    };
  }, [services]);

  if (!services) return null;

  const restoreLabel = t(maximized ? "shell.window.restore" : "shell.window.maximize");
  return (
    <div className="window-controls" role="group" aria-label={t("shell.window.controls")}>
      <button
        type="button"
        className="window-control"
        aria-label={t("shell.window.minimize")}
        title={t("shell.window.minimize")}
        onClick={() => void services.minimize().catch(() => {})}
      >
        <UiIcon name="minimize" />
      </button>
      <button
        type="button"
        className="window-control"
        aria-label={restoreLabel}
        title={restoreLabel}
        onClick={() => {
          void toggleMaximizeWindow().then((next) => {
            if (next !== null) setMaximized(next);
          });
        }}
      >
        <UiIcon name={maximized ? "restore" : "maximize"} />
      </button>
      <button
        type="button"
        className="window-control window-control--close"
        aria-label={t("common.close")}
        title={t("common.close")}
        onClick={() => void services.close().catch(() => {})}
      >
        <UiIcon name="window-close" />
      </button>
    </div>
  );
}
