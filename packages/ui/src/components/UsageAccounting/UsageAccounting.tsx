import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { useI18n } from "../../i18n";
import type { Stats, TimingLedger } from "../../model/types";
import { advanceTiming, amount, cacheRate, formatDuration } from "../../model/usage";
import { platform } from "../../platform";
import { RunTimeChart } from "../RunTimeChart/RunTimeChart";
import { UsageChart } from "../UsageChart/UsageChart";
import "./UsageAccounting.css";

/**
 * Run clocks keep ticking between reads of a live snapshot, for at most as long as the backend
 * says the snapshot stays valid. Polling the same snapshot again does not restart the clock.
 */
function useLiveTiming(stats: Stats | undefined, running: boolean): TimingLedger | undefined {
  const { subscribe, isForeground } = platform().activity;
  const foreground = useSyncExternalStore(subscribe, isForeground);
  const live = stats?.live;
  const key = live ? `${live.run_id}:${live.updated_at}` : "";
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const anchor = useMemo(() => performance.now(), [key]);
  const [now, setNow] = useState(() => performance.now());
  useEffect(() => {
    if (!key || !running || !foreground) return;
    setNow(performance.now());
    const timer = window.setInterval(() => setNow(performance.now()), 1000);
    return () => window.clearInterval(timer);
  }, [key, running, foreground]);
  return running ? advanceTiming(stats, (now - anchor) / 1000) : stats?.timing;
}

/**
 * Overview usage card: one rounded rectangle that reads top to bottom — headline metrics, then the
 * switchable token distribution, then the recorded run times.
 */
export function UsageAccounting({ stats, running = false }: { stats: Stats; running?: boolean }) {
  const { t, locale } = useI18n();
  const timing = useLiveTiming(stats, running);
  const usage = stats.usage ?? {};
  const totals = usage.totals ?? {};
  const number = new Intl.NumberFormat(locale);
  const percent = new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 1 });
  const tokens = amount(totals.total_tokens) ?? (amount(totals.prompt_tokens) ?? 0) + (amount(totals.completion_tokens) ?? 0);
  const rate = cacheRate(totals);
  const metrics = [
    { label: t("overview.metricTokens"), value: number.format(tokens) },
    { label: t("overview.metricCalls"), value: number.format(amount(totals.calls) ?? 0) },
    { label: t("overview.metricCacheRate"), value: rate === undefined ? "—" : percent.format(rate) },
    { label: t("overview.metricDuration"), value: formatDuration(timing?.total_seconds, t) },
  ];

  return (
    <section className="card ov-usage ov-usage--accounting" aria-label={t("overview.usageTitle")}>
      <div className="ov-usage__head">
        <h2 className="card__title">{t("overview.usageTitle")}</h2>
        {stats.live ? <span className="text-caption text-muted">{t("overview.liveCaption")}</span> : null}
      </div>
      <div className="ov-usage__body">
        <dl className="usage-metrics">
          {metrics.map(({ label, value }) => (
            <div key={label} className="usage-metric">
              <dt>{label}</dt>
              <dd className="text-tabular">{value}</dd>
            </div>
          ))}
        </dl>
        <UsageChart usage={usage} />
        <RunTimeChart timing={timing} />
      </div>
    </section>
  );
}
