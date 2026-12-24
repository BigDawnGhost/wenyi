import { useState } from "react";
import { useI18n, type MessageKey } from "../../i18n";
import { operationLabel } from "../../i18n/labels";
import type { UsageLedger } from "../../model/types";
import { tokenParts, usageRows, type UsageGroup } from "../../model/usage";
import "./UsageChart.css";

const COLORS = [
  "var(--chart-series-1)",
  "var(--chart-series-2)",
  "var(--chart-series-3)",
  "var(--chart-series-4)",
  "var(--chart-series-5)",
  "var(--chart-series-6)",
];

export type { UsageGroup };

const GROUPS: { key: UsageGroup; label: MessageKey }[] = [
  { key: "by_stage", label: "overview.byStage" },
  { key: "by_model", label: "data.byModel" },
  { key: "by_provider", label: "data.byProvider" },
];

type PartKey = "cached" | "written" | "uncached" | "unknown" | "output" | "other";
const PARTS: { key: PartKey; label: MessageKey; color: string }[] = [
  { key: "cached", label: "overview.partCached", color: COLORS[0] },
  { key: "written", label: "overview.partWritten", color: COLORS[1] },
  { key: "uncached", label: "overview.partUncached", color: COLORS[2] },
  { key: "unknown", label: "overview.partUnknown", color: COLORS[3] },
  { key: "output", label: "overview.partOutput", color: COLORS[4] },
  { key: "other", label: "overview.partOther", color: COLORS[5] },
];

function partValues(parts: ReturnType<typeof tokenParts>): Record<PartKey, number | undefined> {
  return {
    cached: parts.cachedInput,
    written: parts.writtenInput,
    uncached: parts.uncachedInput,
    unknown: parts.unknownInput,
    output: parts.output,
    other: parts.other,
  };
}

/**
 * Usage breakdown from the usage ledger: switchable by stage, model or provider. Every bar is a
 * stacked bar of the reported token categories, scaled against the largest row.
 */
export function UsageChart({ usage }: { usage: UsageLedger }) {
  const { t, locale } = useI18n();
  const [group, setGroup] = useState<UsageGroup>("by_stage");
  const rows = usageRows(usage, group).map((row) => ({
    ...row,
    name: row.label ?? (group === "by_stage" ? operationLabel(row.id, t) : row.id),
    parts: tokenParts(row.slot),
  }));
  const max = Math.max(1, ...rows.map((row) => row.parts.total));
  const grand = rows.reduce((sum, row) => sum + row.parts.total, 0);
  const present = new Set<PartKey>();
  for (const row of rows) {
    const values = partValues(row.parts);
    for (const part of PARTS) if (values[part.key]) present.add(part.key);
  }
  const number = new Intl.NumberFormat(locale);
  const compact = new Intl.NumberFormat(locale, { notation: "compact", maximumFractionDigits: 1 });
  const percent = new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 0 });

  return (
    <section className="usage-chart" aria-label={t("overview.distribution")}>
      <div className="usage-chart__head">
        <h3 className="ov-section-title">{t("overview.distribution")}</h3>
        <div className="seg-switch" role="group" aria-label={t("overview.groupBy")}>
          {GROUPS.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`bevel${group === item.key ? " is-active" : ""}`}
              aria-pressed={group === item.key}
              onClick={() => setGroup(item.key)}
            >
              {t(item.label)}
            </button>
          ))}
        </div>
      </div>
      <div className="usage-chart__body">
        {rows.length === 0 ? (
          <p className="text-body text-muted">{t("overview.groupEmpty")}</p>
        ) : (
          <>
            <div
              className="usage-bars"
              role="img"
              aria-label={rows
                .map((row) => t("overview.barSummary", { label: row.name, count: number.format(row.parts.total) }))
                .join(t("eventLog.listSeparator"))}
            >
              {rows.map((row) => {
                const values = partValues(row.parts);
                const rate =
                  row.parts.input > 0 && row.parts.cachedInput !== undefined
                    ? percent.format(row.parts.cachedInput / row.parts.input)
                    : "—";
                return (
                  <div
                    key={row.id}
                    className="usage-bar-row"
                    title={t("overview.barTitle", {
                      label: row.name,
                      input: number.format(row.parts.input),
                      output: number.format(row.parts.output),
                      cached: row.parts.cachedInput === undefined ? "—" : number.format(row.parts.cachedInput),
                      calls: number.format(Number(row.slot.calls) || 0),
                      rate,
                    })}
                  >
                    <span className="usage-label">{row.name}</span>
                    <div className="usage-track" role="presentation">
                      <div className="usage-fill" style={{ width: `${Math.max(2, (row.parts.total / max) * 100)}%` }}>
                        {PARTS.filter((part) => values[part.key]).map((part) => (
                          <span key={part.key} style={{ flex: `${values[part.key] ?? 0} 1 0`, backgroundColor: part.color }} />
                        ))}
                      </div>
                    </div>
                    <span className="usage-value text-caption text-muted text-tabular">{compact.format(row.parts.total)}</span>
                  </div>
                );
              })}
            </div>
            <div className="usage-legend-line">
              {PARTS.filter((part) => present.has(part.key)).map((part) => (
                <span key={part.key}>
                  <i style={{ backgroundColor: part.color }} />
                  {t(part.label)}
                </span>
              ))}
              <span className="text-faint">{t("overview.totalTokens", { count: compact.format(grand) })}</span>
            </div>
          </>
        )}
      </div>
    </section>
  );
}
