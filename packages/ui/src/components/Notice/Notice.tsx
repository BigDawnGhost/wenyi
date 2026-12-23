import type { ReactNode } from "react";
import { useI18n } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import { UiIcon } from "../UiIcon/UiIcon";

/** Error/notice block. role=alert for errors so assistive tech announces them. */
export function Notice({ tone = "danger", children }: { tone?: "danger" | "info"; children: ReactNode }) {
  return (
    <div className={tone === "info" ? "notice notice--info" : "notice"} role={tone === "danger" ? "alert" : "status"}>
      <UiIcon name={tone === "danger" ? "alert" : "info"} className="icon--sm" />
      <div className="notice__body">{children}</div>
    </div>
  );
}

/**
 * Renders any failure (ApiError, Error, envelope or text) as a localized Notice; known API
 * error codes get the interface's own wording. Optional retry link for failed reads.
 */
export function ErrorNotice({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useI18n();
  if (!error) return null;
  return (
    <Notice>
      <span>{errorMessage(error, t)}</span>
      {onRetry ? (
        <>
          {" "}
          <button type="button" className="link" onClick={onRetry}>
            {t("common.retry")}
          </button>
        </>
      ) : null}
    </Notice>
  );
}
