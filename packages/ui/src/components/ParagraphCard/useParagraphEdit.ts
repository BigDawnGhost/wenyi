import { useCallback, useState } from "react";
import { api } from "../../api";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { useInvalidate } from "../../hooks/useAsync";
import { useI18n } from "../../i18n";
import { isStaleWrite } from "../../model/review";
import type { ReaderSegment } from "../../model/types";
import { toast } from "../Toast/Toast";

export type ParagraphEdit = {
  /** The text in the editor; kept while the drawer switches tabs. */
  draft: string;
  setDraft: (value: string) => void;
  /** Start editing (optionally from a history version) unless a draft is already in progress. */
  begin: (value?: string) => void;
  /** The saved text changed after editing started: saving would overwrite it. */
  stale: boolean;
  /** The server rejected the last save because the paragraph had changed. */
  conflict: boolean;
  dirty: boolean;
  saving: boolean;
  error: unknown;
  save: () => Promise<void>;
  /** Replace the draft with the latest saved text. */
  loadLatest: () => void;
  /** Keep the draft and save it over the latest saved text next time. */
  keepDraft: () => void;
  revert: () => void;
  /** Read the paragraph's saved text again. */
  reload: () => void;
};

/**
 * Translation editing for one paragraph with optimistic concurrency. The baseline is the saved
 * target when editing started and is sent as `expected_target`; `null` (untranslated) and `""`
 * (saved empty translation) stay distinct. A stale baseline blocks saving until the user picks
 * the latest text or keeps their draft; a 409 keeps the draft and reloads the paragraph.
 */
export function useParagraphEdit(
  chapterIndex: number,
  segment: ReaderSegment,
  onRefresh: (index: number) => Promise<void>,
): ParagraphEdit {
  const { t } = useI18n();
  const projectId = useActiveProjectId();
  const invalidate = useInvalidate();
  const [started, setStarted] = useState(false);
  const [baseline, setBaseline] = useState<string | null>(segment.target);
  const [draft, setDraft] = useState(segment.target ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [conflict, setConflict] = useState(false);

  const current = segment.target;
  const begin = useCallback(
    (value?: string) => {
      if (!started) {
        setStarted(true);
        setBaseline(current);
        setDraft(value ?? current ?? "");
        setError(null);
        setConflict(false);
      } else if (value !== undefined) {
        setDraft(value);
      }
    },
    [started, current],
  );

  const resetTo = (value: string | null, keep: boolean) => {
    setBaseline(value);
    if (!keep) setDraft(value ?? "");
    setConflict(false);
    setError(null);
  };

  const stale = started && baseline !== current;
  const dirty = draft !== (baseline ?? "");

  const save = async () => {
    if (saving || stale || !dirty) return;
    setSaving(true);
    setError(null);
    setConflict(false);
    try {
      await api.editSegment(projectId, chapterIndex, segment.index, draft, baseline);
      // Reload the saved target first, so the new baseline matches what the reader shows.
      await onRefresh(segment.index).catch(() => undefined);
      setBaseline(draft);
      toast.success(t("review.translationSaved"));
      void invalidate(
        ["segment-history", projectId, chapterIndex, segment.index],
        ["precision-drafts", projectId, chapterIndex, segment.index],
        ["chapter-issues", projectId, chapterIndex],
        ["chapters", projectId],
      );
    } catch (failure) {
      if (isStaleWrite(failure)) {
        setConflict(true);
        await onRefresh(segment.index).catch(() => undefined);
      } else {
        setError(failure);
      }
    } finally {
      setSaving(false);
    }
  };

  return {
    draft,
    setDraft,
    begin,
    stale,
    conflict,
    dirty,
    saving,
    error,
    save,
    loadLatest: () => resetTo(current, false),
    keepDraft: () => resetTo(current, true),
    revert: () => setDraft(baseline ?? ""),
    reload: () => void onRefresh(segment.index).catch((failure: unknown) => setError(failure)),
  };
}
