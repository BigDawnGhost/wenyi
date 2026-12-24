import { useI18n } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import { Notice } from "../Notice/Notice";

/** Localized failure notice for the workbench regions, with an optional retry link. */
export function ReaderError({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useI18n();
  if (!error) return null;
  return (
    <Notice>
      <span>{errorMessage(error, t)}</span>
      {onRetry ? (
        <>
          {" "}
          <button type="button" className="link-btn" onClick={onRetry}>{t("common.retry")}</button>
        </>
      ) : null}
    </Notice>
  );
}
