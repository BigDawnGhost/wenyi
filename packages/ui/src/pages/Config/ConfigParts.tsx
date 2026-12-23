import type { ReactNode } from "react";
import { Notice } from "../../components/Notice/Notice";
import { useI18n, type Locale } from "../../i18n";
import { errorMessage, isErrorEnvelope } from "../../lib/error-codes";

/** Global settings live outside the project views, at `#/settings`. */
export const openGlobalSettings = () => {
  window.location.hash = "#/settings";
};

/** One card of the config page: title and meta in the head, content below. */
export function ConfigCard({ title, meta, children }: { title: string; meta?: ReactNode; children: ReactNode }) {
  return (
    <section className="card ov-usage">
      <div className="ov-usage__head">
        <h2 className="card__title">{title}</h2>
        {meta ? <span className="card__meta text-tabular">{meta}</span> : null}
      </div>
      <div className="ov-usage__body">{children}</div>
    </section>
  );
}

/**
 * A failed request in the user's language. A configuration rejection also shows the server's
 * explanation, which names the field to correct.
 */
export function FailureNotice({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useI18n();
  if (!error) return null;
  const message = errorMessage(error, t);
  const envelope = isErrorEnvelope(error) ? error : undefined;
  const explain = envelope && (envelope.code === "invalid_configuration" || envelope.status === 422);
  const detail = explain && envelope.detail && envelope.detail !== message ? envelope.detail : undefined;
  return (
    <Notice>
      <span>{message}</span>
      {detail ? <span className="config-error__detail text-code">{detail}</span> : null}
      {onRetry ? (
        <button type="button" className="link config-error__retry" onClick={onRetry}>
          {t("projectConfig.retry")}
        </button>
      ) : null}
    </Notice>
  );
}

/** Date and minute of an event timestamp, or the raw text when it does not parse. */
export function formatAt(iso: string | null | undefined, locale: Locale): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat(locale, {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

/** A config value as text; booleans read as a tinted on/off word. */
export function ConfigValue({ value }: { value: unknown }) {
  const { t } = useI18n();
  if (typeof value === "boolean") {
    return (
      <span className="config-bool" data-on={value ? "true" : "false"}>
        {t(value ? "projectConfig.on" : "projectConfig.off")}
      </span>
    );
  }
  if (value === null || value === undefined || value === "") return <>—</>;
  return <>{typeof value === "string" || typeof value === "number" ? String(value) : JSON.stringify(value)}</>;
}
