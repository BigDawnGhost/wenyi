import { useQuery } from "@tanstack/react-query";
import { api } from "../../api";
import { EmptyState } from "../../components/EmptyState/EmptyState";
import { ErrorNotice } from "../../components/Notice/Notice";
import { ObservedProfiles } from "../../components/ObservedProfiles/ObservedProfiles";
import { ProgressTools } from "../../components/ProgressTools/ProgressTools";
import { UsageAccounting } from "../../components/UsageAccounting/UsageAccounting";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { useAsync } from "../../hooks/useAsync";
import { useLiveProgress } from "../../hooks/useProgress";
import { useWorkflow } from "../../hooks/useWorkflow";
import { useI18n } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import type { ObservedConfig, Stats } from "../../model/types";
import { platform } from "../../platform";

/** Usage refresh while a run is active and the backend has no live snapshot to say otherwise. */
const STATS_POLL_MS = 5000;

/** While a run publishes live statistics, read again before the snapshot it served expires. */
export function statsRefreshMs(stats: Stats | undefined): number {
  const valid = stats?.live?.valid_for_seconds;
  return typeof valid === "number" && valid > 0 ? Math.max(1000, valid * 1000) : STATS_POLL_MS;
}

/** Key of the overview's model-call observation; it is read from the event log, so it refreshes with it. */
export const observedKey = (pid: string) => ["events", pid, "observed-config"] as const;

/**
 * Default view: usage & run time, usage distribution and model-call observation for the active
 * project. Workflow progress lives on the project bar's bottom edge; the floating key starts,
 * pauses or resumes the project's task.
 */
export function OverviewView() {
  const { t } = useI18n();
  const projectId = useActiveProjectId();
  const enabled = Boolean(projectId);
  const { busy } = useWorkflow(projectId);
  const { connected } = useLiveProgress(projectId);
  const stats = useQuery({
    queryKey: ["stats", projectId],
    queryFn: () => api.getStats(projectId),
    enabled,
    refetchInterval: (query) => (busy ? platform().progressInterval(connected, statsRefreshMs(query.state.data)) : false),
  });
  const observed = useAsync<ObservedConfig>(observedKey(projectId), () => api.observedConfig(projectId), { enabled });

  if (!enabled) {
    return (
      <div className="view progress-view">
        <div className="view-scroll">
          <div className="view-wrap">
            <EmptyState icon="layers" title={t("overview.noProject")} />
          </div>
        </div>
      </div>
    );
  }

  const failure = (error: unknown) => (error ? errorMessage(error, t) : null);
  return (
    <div className="view view--tools progress-view">
      <div className="view-scroll">
        <div className="view-wrap">
          <ErrorNotice error={failure(stats.error)} onRetry={() => void stats.refetch()} />
          {stats.data ? (
            <UsageAccounting stats={stats.data} running={busy} />
          ) : stats.isPending && !stats.error ? (
            <p className="text-body text-muted" role="status">{t("overview.loadingUsage")}</p>
          ) : null}
          <ErrorNotice error={failure(observed.error)} onRetry={observed.reload} />
          {observed.data ? (
            <ObservedProfiles profiles={observed.data.observed_profiles} usageEvents={observed.data.usage_events} />
          ) : observed.loading ? (
            <p className="text-body text-muted" role="status">{t("overview.loadingObserved")}</p>
          ) : null}
        </div>
      </div>
      <ProgressTools projectId={projectId} />
    </div>
  );
}
