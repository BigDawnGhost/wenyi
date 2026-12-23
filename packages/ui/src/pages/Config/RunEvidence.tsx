import { EVENT_LIMIT } from "../../api";
import { EmptyState } from "../../components/EmptyState/EmptyState";
import { useI18n, type MessageKey } from "../../i18n";
import type { ObservedConfig } from "../../model/types";
import { planModel } from "./configDocument";
import { ConfigCard, ConfigValue, FailureNotice, formatAt } from "./ConfigParts";

/** Snapshot fields with a label of their own; anything else shows its raw key. */
const SNAPSHOT_LABELS: Record<string, MessageKey> = {
  review: "projectConfig.snapshot.review",
  polish: "projectConfig.snapshot.polish",
  book_understanding: "projectConfig.snapshot.book_understanding",
  review_concurrency: "projectConfig.snapshot.review_concurrency",
  review_output_retries: "projectConfig.snapshot.review_output_retries",
};

/**
 * Facts the event log recorded about the last run: the configuration snapshot taken at
 * initialization, the newest routing plan and the model calls actually made. They describe what
 * happened, not what the page currently sets, and are labelled as such.
 */
export function RunEvidence({
  observed,
  loading,
  error,
  onRetry,
}: {
  observed: ObservedConfig | undefined;
  loading: boolean;
  error: unknown;
  onRetry: () => void;
}) {
  const { t, locale } = useI18n();
  const snapshot = observed?.run_initialized ?? null;
  const entries = Object.entries(snapshot?.config ?? {});
  const plan = observed?.routing_plan ?? null;
  const profiles = observed?.observed_profiles ?? [];
  const translationModel = plan ? planModel(plan.routes, "translation.body") : "";

  return (
    <section className="config-evidence" aria-labelledby="config-evidence-title">
      <header className="config-evidence__head">
        <h2 id="config-evidence-title" className="config-evidence__title">
          {t("projectConfig.lastRun")}
        </h2>
        <p className="config-empty">{t("projectConfig.lastRunHelp")}</p>
      </header>
      {error && !observed ? <FailureNotice error={error} onRetry={onRetry} /> : null}
      {loading ? (
        <p className="config-empty" role="status">
          {t("projectConfig.loading")}
        </p>
      ) : null}

      {observed ? (
        <>
          <ConfigCard
            title={t("projectConfig.snapshot")}
            meta={snapshot?.at ? t("projectConfig.snapshotMeta", { time: formatAt(snapshot.at, locale) }) : undefined}
          >
            {entries.length === 0 ? (
              <EmptyState icon="file" title={t("projectConfig.snapshotEmpty")} />
            ) : (
              <dl className="config-kv">
                {entries.map(([key, value]) => (
                  <div key={key} className="config-kv__row">
                    <dt>{SNAPSHOT_LABELS[key] ? t(SNAPSHOT_LABELS[key]) : key}</dt>
                    <dd className="text-tabular">
                      <ConfigValue value={value} />
                    </dd>
                  </div>
                ))}
              </dl>
            )}
          </ConfigCard>

          <ConfigCard title={t("projectConfig.lastModels")} meta={t("projectConfig.lastModelsMeta")}>
            <dl className="config-kv">
              <div className="config-kv__row">
                <dt>{t("projectConfig.planModel")}</dt>
                <dd className="text-code">{translationModel || "—"}</dd>
              </div>
              <div className="config-kv__row">
                <dt>{t("projectConfig.planAt")}</dt>
                <dd className="text-tabular">{formatAt(plan?.at, locale)}</dd>
              </div>
              <div className="config-kv__row">
                <dt>{t("projectConfig.observedModels")}</dt>
                <dd className="config-route">
                  {profiles.length === 0
                    ? "—"
                    : profiles.map((profile) => (
                        <span key={[profile.profile, profile.connection, profile.provider, profile.model].join("\u0000")}>
                          {t("projectConfig.observedCalls", {
                            model: profile.profile || profile.model || "—",
                            count: profile.calls,
                          })}
                        </span>
                      ))}
                  {observed.usage_events >= EVENT_LIMIT ? (
                    <span className="config-route__ops">
                      {t("projectConfig.observedLimit", { count: observed.usage_events })}
                    </span>
                  ) : null}
                </dd>
              </div>
            </dl>
          </ConfigCard>
        </>
      ) : null}
    </section>
  );
}
