import { useEffect, useId, useMemo, useRef, useState } from "react";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import type { DraftModelPingRequest, ModelPingResult } from "../../model/types";
import { Badge } from "../Badge/Badge";
import { Button } from "../Button/Button";
import { Notice } from "../Notice/Notice";
import { UiIcon } from "../UiIcon/UiIcon";
import { probeDetail } from "./listingFailure";

/** Seconds a probe has been open, so a slow provider does not read as a frozen button. */
function useElapsedSeconds(active: boolean): number | undefined {
  const [elapsed, setElapsed] = useState<number>();
  useEffect(() => {
    if (!active) {
      setElapsed(undefined);
      return;
    }
    const started = performance.now();
    setElapsed(0);
    const timer = window.setInterval(() => setElapsed(Math.floor((performance.now() - started) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, [active]);
  return elapsed;
}

/**
 * Live test of the dialog's current, unsaved connection. One short request per model; results
 * belong to the draft they tested and disappear as soon as the form changes.
 */
export function ModelConnectivity({ draft, disabled }: { draft: DraftModelPingRequest; disabled: boolean }) {
  const { t } = useI18n();
  const titleId = useId();
  const signature = useMemo(() => Symbol(), [draft]);
  const inFlight = useRef(false);
  const [pending, setPending] = useState(false);
  const [reply, setReply] = useState<{ signature: symbol; results?: ModelPingResult[]; error?: unknown }>();
  const elapsed = useElapsedSeconds(pending);
  const hasModels = Object.keys(draft.models).length > 0;
  const current = reply?.signature === signature ? reply : undefined;
  const results = current?.results;
  const failed = results?.filter((result) => !result.ok).length ?? 0;

  const ping = async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    setPending(true);
    setReply(undefined);
    try {
      // A typed key stays out of any cache: the request object lives only in this call.
      setReply({ signature, results: await api.pingDraftModels(draft) });
    } catch (error) {
      setReply({ signature, error });
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  };

  return (
    <section className="provider-connectivity" aria-labelledby={titleId}>
      <div className="provider-connectivity__head">
        <div className="provider-connectivity__text">
          <h3 className="provider-section-title" id={titleId}>{t("connectivity.title")}</h3>
          <span className="provider-hint">{hasModels ? t("connectivity.description") : t("connectivity.addModelFirst")}</span>
        </div>
        <div className="cluster">
          {pending && elapsed !== undefined ? (
            <span className="provider-hint text-tabular">{t("connectivity.elapsed", { seconds: elapsed })}</span>
          ) : null}
          <Button
            variant="outline"
            size="sm"
            icon={<UiIcon name="zap" className="icon--sm" />}
            disabled={!hasModels || disabled}
            busy={pending}
            onClick={() => void ping()}
          >
            {pending ? t("connectivity.testing") : t("connectivity.test")}
          </Button>
        </div>
      </div>
      {current?.error ? <Notice>{errorMessage(current.error, t)}</Notice> : null}
      <p role="status" className={results ? "provider-hint" : "sr-only"}>
        {results
          ? results.length === 0
            ? t("connectivity.none")
            : failed
              ? t("connectivity.someFailed", { failed, total: results.length })
              : t("connectivity.allPassed", { total: results.length })
          : null}
      </p>
      {results && results.length > 0 ? (
        <div className="table-wrap">
          <table className="table provider-connectivity__table">
            <thead>
              <tr>
                <th scope="col">{t("connectivity.model")}</th>
                <th scope="col">{t("connectivity.status")}</th>
                <th scope="col">{t("connectivity.latency")}</th>
                <th scope="col">{t("connectivity.detail")}</th>
              </tr>
            </thead>
            <tbody>
              {results.map((result) => (
                <tr key={result.profile}>
                  <td className="text-code">{result.model}</td>
                  <td>
                    <Badge tone={result.ok ? "success" : "danger"}>
                      {result.ok ? t("connectivity.passed") : t("connectivity.failed")}
                    </Badge>
                  </td>
                  <td className="text-tabular">{result.latency_ms == null ? "—" : `${result.latency_ms} ms`}</td>
                  <td>{probeDetail(t, result)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
