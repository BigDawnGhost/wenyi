import { api } from "../../api";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { useInvalidate } from "../../hooks/useAsync";
import { PROSE_PAUSE_MS, SaveConflict, useAutosave, type Autosave, type DraftKey } from "../../hooks/useAutosave";
import { useI18n } from "../../i18n";
import { isStaleWrite } from "../../model/review";
import type { ReaderSegment } from "../../model/types";

export const paragraphDraftKey = (projectId: string, chapterIndex: number, segmentIndex: number): DraftKey =>
  ["paragraph", projectId, chapterIndex, segmentIndex];

/**
 * Translation editing for one paragraph. The saved target the edit started from goes along as
 * `expected_target`; `null` (untranslated) and `""` (saved empty translation) stay distinct. When
 * the paragraph changed elsewhere the server refuses the write, the paragraph is read again and
 * the person chooses between both texts.
 */
export function useParagraphEdit(
  chapterIndex: number,
  segment: ReaderSegment,
  blocked: boolean,
  onRefresh: (index: number) => Promise<void>,
): Autosave<string | null> {
  const { t } = useI18n();
  const projectId = useActiveProjectId();
  const invalidate = useInvalidate();
  return useAutosave<string | null>({
    key: paragraphDraftKey(projectId, chapterIndex, segment.index),
    saved: segment.target,
    save: async (draft, base) => {
      try {
        await api.editSegment(projectId, chapterIndex, segment.index, draft ?? "", base);
      } catch (error) {
        if (!isStaleWrite(error)) throw error;
        await onRefresh(segment.index);
        throw new SaveConflict();
      }
      await onRefresh(segment.index).catch(() => undefined);
      void invalidate(
        ["segment-history", projectId, chapterIndex, segment.index],
        ["precision-drafts", projectId, chapterIndex, segment.index],
        ["chapter-issues", projectId, chapterIndex],
        ["chapters", projectId],
      );
      return draft;
    },
    pause: PROSE_PAUSE_MS,
    blocked,
    label: t("workbench.editor.place", { chapter: chapterIndex + 1, paragraph: segment.position + 1 }),
  });
}
