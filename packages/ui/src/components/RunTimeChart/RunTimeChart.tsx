import { useI18n } from "../../i18n";
import { operationLabel } from "../../i18n/labels";
import type { TimingLedger } from "../../model/types";
import { formatDuration, runStatusLabel, runStatusTone, timingRuns } from "../../model/usage";
import "./RunTimeChart.css";

/** Recorded workflow runs as compact tiles (label + duration/status above a bar scaled to the longest run). */
export function RunTimeChart({ timing }: { timing: TimingLedger | undefined }) {
  const { t, locale } = useI18n();
  const runs = timingRuns(timing);
  const max = Math.max(1, ...runs.map((run) => run.seconds ?? 0));
  const date = new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" });
  const started = (value: string) => {
    const parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? undefined : t("overview.runStarted", { time: date.format(parsed) });
  };
  return (
    <section className="runtime-chart" aria-label={t("overview.runTime")}>
      <div className="runtime-head">
        <h3 className="ov-section-title">{t("overview.runTime")}</h3>
        {runs.length > 0 ? (
          <span className="text-caption text-muted text-tabular">{t("overview.runCount", { count: runs.length })}</span>
        ) : null}
      </div>
      {runs.length === 0 ? (
        <p className="runtime-empty text-caption text-muted">{t("overview.noRuns")}</p>
      ) : (
        <ul className="runtime-list">
          {runs.map((run) => (
            <li key={run.id} className="runtime-row" title={started(run.startedAt)}>
              <div className="runtime-row__top">
                <span className="runtime-label text-caption text-muted">{operationLabel(run.operation || "workflow", t)}</span>
                <span className="runtime-value text-caption text-muted text-tabular">
                  {t("overview.runValue", { duration: formatDuration(run.seconds, t), status: runStatusLabel(run.status, t) })}
                </span>
              </div>
              <div className="runtime-track">
                <div
                  className={`runtime-fill is-${runStatusTone(run.status)}`}
                  style={{ width: `${Math.max(4, ((run.seconds ?? 0) / max) * 100)}%` }}
                />
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
