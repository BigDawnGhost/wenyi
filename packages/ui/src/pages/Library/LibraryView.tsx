import { api } from "../../api";
import { EmptyState } from "../../components/EmptyState/EmptyState";
import { GlossaryPanel } from "../../components/GlossaryPanel/GlossaryPanel";
import { Notice } from "../../components/Notice/Notice";
import { StylePanel } from "../../components/StylePanel/StylePanel";
import { SummaryPanel } from "../../components/SummaryPanel/SummaryPanel";
import { useI18n, type MessageKey } from "../../i18n";
import { errorMessage, isApiFailure } from "../../lib/error-codes";
import type { AnalysisPayload } from "../../model/types";
import { useAsync } from "../../hooks/useAsync";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { useWorkflow } from "../../hooks/useWorkflow";
import type { LibraryTab } from "../../hooks/useRoute";
import "./LibraryView.css";

const TABS: { id: LibraryTab; label: MessageKey }[] = [
  { id: "terms", label: "library.tab.terms" },
  { id: "style", label: "library.tab.style" },
  { id: "summary", label: "library.tab.summary" },
];

/** `GET /analysis` answers 409 until preparation has written the book state. */
const notPrepared = (error: unknown) => isApiFailure(error) && error.status === 409;

/**
 * Library view: one tab strip for the three reference materials — terms, style and the merged
 * summary tab (whole-book synopsis + chapter digests). Only the active tab mounts its panel;
 * all three tabs fill the view height.
 */
export function LibraryView({
  tab = "terms",
  onTabChange,
  onGoChapter,
}: {
  tab?: LibraryTab;
  onTabChange: (tab: LibraryTab) => void;
  onGoChapter: (chapterIndex: number) => void;
}) {
  const { t } = useI18n();
  const projectId = useActiveProjectId();
  const activeTab: LibraryTab = TABS.some((item) => item.id === tab) ? tab : "terms";
  const { busy } = useWorkflow(projectId);
  const analysisState = useAsync<AnalysisPayload>(["analysis", projectId], () => api.getAnalysis(projectId), {
    enabled: Boolean(projectId) && activeTab !== "terms",
  });
  const blockedReason = busy ? t("library.analysis.busy") : undefined;
  const saved = (payload: AnalysisPayload) => {
    analysisState.setData(payload);
    analysisState.reload();
  };

  const analysisBody = () => {
    const data = analysisState.data;
    if (!data) {
      if (analysisState.error) {
        if (notPrepared(analysisState.error)) {
          return <EmptyState icon="book" title={t("library.analysis.notPrepared")} hint={t("library.analysis.notPreparedHint")} />;
        }
        return (
          <Notice>
            <span>{errorMessage(analysisState.error, t)}</span>{" "}
            <button type="button" className="link-btn" onClick={analysisState.reload}>{t("common.retry")}</button>
          </Notice>
        );
      }
      return <p className="text-body text-muted" role="status">{t("library.analysis.loading")}</p>;
    }
    return activeTab === "style" ? (
      <StylePanel projectId={projectId} data={data} blockedReason={blockedReason} onSaved={saved} />
    ) : (
      <SummaryPanel projectId={projectId} data={data} blockedReason={blockedReason} onSaved={saved} onGoChapter={onGoChapter} />
    );
  };

  return (
    <div className="view view--tools lib-view">
      <div className="view-fill">
        <div className="view-wrap">
          <div className="lib-tabs" role="tablist" aria-label={t("library.tabs")}>
            {TABS.map((item) => {
              const active = item.id === activeTab;
              return (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  className={active ? "is-active" : undefined}
                  onClick={() => onTabChange(item.id)}
                >
                  {t(item.label)}
                </button>
              );
            })}
          </div>

          <div className="card lib-card" role="tabpanel" aria-label={t(TABS.find((item) => item.id === activeTab)!.label)}>
            {activeTab === "terms" ? <GlossaryPanel projectId={projectId} /> : analysisBody()}
          </div>
        </div>
      </div>
    </div>
  );
}
