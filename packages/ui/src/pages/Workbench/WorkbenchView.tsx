import { useMemo, useRef, useState } from "react";
import { api } from "../../api";
import { ChapterPopover } from "../../components/ChapterPopover/ChapterPopover";
import { ChapterRail } from "../../components/ChapterRail/ChapterRail";
import { ChapterReader } from "../../components/ChapterReader/ChapterReader";
import { ReaderError } from "../../components/ChapterReader/ReaderError";
import { Notice } from "../../components/Notice/Notice";
import { ReaderTools } from "../../components/ReaderTools/ReaderTools";
import type { ReaderPanelKind } from "../../components/ReaderPanel/ReaderPanel";
import { ReviewDrawer } from "../../components/ReviewDrawer/ReviewDrawer";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { useAsync } from "../../hooks/useAsync";
import { useWorkflow } from "../../hooks/useWorkflow";
import { useI18n } from "../../i18n";
import { allChaptersTranslated, parseChapterIssues } from "../../model/review";
import type { AnalysisPayload, ChapterSummary, ProjectDetail } from "../../model/types";
import "./WorkbenchView.css";

type JumpFocus = { chapter: number; segment: number; nonce: number } | null;

/** Chapter list and issues refresh at this cadence while a run is saving translations. */
const LIVE_REFRESH_MS = 5_000;

export type WorkbenchViewProps = {
  chapterIndex?: number;
  onSelectChapter: (chapterIndex: number) => void;
};

/**
 * Proofreading workbench: a centred bilingual reading column, the floating chapter rail on the
 * left, and tool keys on the right that open the chapter directory, the chapter digest and the
 * whole-book review record in a shared gutter panel. Mounted per project (keyed by the shell).
 */
export function WorkbenchView({ chapterIndex, onSelectChapter }: WorkbenchViewProps) {
  const { t } = useI18n();
  const projectId = useActiveProjectId();
  const { busy } = useWorkflow(projectId);
  const live = busy ? LIVE_REFRESH_MS : false;
  const enabled = Boolean(projectId);
  const projectState = useAsync<ProjectDetail>(["project", projectId], () => api.getProject(projectId), { enabled });
  const chaptersState = useAsync<ChapterSummary[]>(["chapters", projectId], () => api.listChapters(projectId), {
    enabled,
    refetchInterval: live,
  });
  const analysisState = useAsync<AnalysisPayload>(["analysis", projectId], () => api.getAnalysis(projectId), { enabled });

  const chapters = useMemo(() => chaptersState.data ?? [], [chaptersState.data]);
  const active: ChapterSummary | undefined = chapters.find((chapter) => chapter.index === chapterIndex) ?? chapters[0];
  const activeIndex = active?.index;
  const project = projectState.data;
  const initialized = project?.initialized ?? false;

  const issuesState = useAsync<Record<string, unknown>[]>(
    ["chapter-issues", projectId, activeIndex],
    () => api.chapterIssues(projectId, activeIndex ?? 0),
    { enabled: enabled && activeIndex !== undefined && initialized, refetchInterval: live },
  );
  const issues = useMemo(() => parseChapterIssues(issuesState.data ?? []), [issuesState.data]);

  const [filterIssue, setFilterIssue] = useState(false);
  const [panel, setPanel] = useState<ReaderPanelKind | null>(null);
  const [focus, setFocus] = useState<JumpFocus>(null);
  const nonceRef = useRef(0);

  // Panels stay open across chapter switches and filter changes: only their own ✕ or clicking
  // the same tool key again closes them.
  const selectChapter = (index: number) => {
    setFilterIssue(false);
    setFocus(null);
    onSelectChapter(index);
  };

  const locate = (chapter: number, segment: number) => {
    nonceRef.current += 1;
    setFocus({ chapter, segment, nonce: nonceRef.current });
    setFilterIssue(false);
    onSelectChapter(chapter);
  };

  const digest = activeIndex === undefined ? undefined : analysisState.data?.chapter_digests.find((entry) => entry.index === activeIndex);
  const sourceLang = project?.source_lang && project.source_lang !== "auto" ? project.source_lang : undefined;
  const targetLang = project?.target_lang ?? undefined;
  const readerFocus = focus && focus.chapter === activeIndex ? focus : null;
  const reviewBlocked = !initialized
    ? t("workbench.review.prepareFirst")
    : !allChaptersTranslated(chapters)
      ? t("review.wholeBookReviewIsAvailableOnceAll")
      : null;

  if (chaptersState.error && !chaptersState.data) {
    return <div className="view wb-view"><div className="wb-fallback"><ReaderError error={chaptersState.error} onRetry={chaptersState.reload} /></div></div>;
  }
  if (!chaptersState.data || !project) {
    return (
      <div className="view wb-view">
        <div className="wb-fallback">
          {projectState.error ? (
            <ReaderError error={projectState.error} onRetry={projectState.reload} />
          ) : (
            <p className="text-body text-muted" role="status">{t("workbench.loadingChapters")}</p>
          )}
        </div>
      </div>
    );
  }
  if (!active) {
    return <div className="view wb-view"><div className="wb-fallback"><p className="text-body text-muted">{t("workbench.noChapters")}</p></div></div>;
  }

  return (
    <div className="view wb-view">
      {panel === "chapters" ? (
        <ChapterPopover
          chapters={chapters}
          activeIndex={active.index}
          onSelect={selectChapter}
          onClose={() => setPanel(null)}
          busy={busy}
          initialized={initialized}
        />
      ) : null}

      <div className="rv-reader">
        <div className="rv-col">
          <header className="rv-chapter">
            <h2>{active.title_translated?.trim() || active.title || t("common.untitledChapter")}</h2>
          </header>

          {!initialized ? <Notice tone="info">{t("workbench.sourceOnly")}</Notice> : null}
          {busy ? <p className="wb-live text-caption text-faint" role="status">{t("proofreading.pauseToEdit")}</p> : null}
          <ReaderError error={issuesState.error} onRetry={issuesState.reload} />

          <ChapterReader
            key={`${projectId}:${active.index}`}
            chapterIndex={active.index}
            issues={issues}
            filterIssue={filterIssue}
            focus={readerFocus}
            sourceLang={sourceLang}
            targetLang={targetLang}
            busy={busy}
            initialized={initialized}
          />
        </div>
      </div>

      <ChapterRail chapters={chapters} activeIndex={active.index} onSelect={selectChapter} />

      <ReaderTools
        panel={panel}
        onOpenPanel={setPanel}
        onClosePanel={() => setPanel(null)}
        issueCount={issues.length}
        filterIssue={filterIssue}
        onToggleFilter={() => setFilterIssue((value) => !value)}
        digest={digest?.digest}
      />

      {panel === "review" ? (
        <ReviewDrawer onClose={() => setPanel(null)} onLocate={locate} busy={busy} reviewBlocked={reviewBlocked} />
      ) : null}
    </div>
  );
}
