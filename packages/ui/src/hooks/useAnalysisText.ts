import { AnalysisConflict, fieldText, saveAnalysisEdits, saveChapterDigest } from "../api/analysis-edits";
import type { AnalysisPayload } from "../model/types";
import { PROSE_PAUSE_MS, SaveConflict, useAutosave, type Autosave } from "./useAutosave";

/** A text field of the analysis document by name, or a chapter digest by chapter index. */
export type AnalysisItem = string | number;

const savedText = (payload: AnalysisPayload, item: AnalysisItem) =>
  typeof item === "number"
    ? payload.chapter_digests.find((entry) => entry.index === item)?.digest ?? ""
    : fieldText(payload.analysis[item]);

/** One text of the book analysis, saved by itself without touching the texts around it. */
export function useAnalysisText({
  projectId,
  data,
  item,
  label,
  blocked,
  onSaved,
}: {
  projectId: string;
  data: AnalysisPayload;
  item: AnalysisItem;
  label: string;
  /** A run owns the project; the backend refuses the write. */
  blocked: boolean;
  /** The payload as it now stands on the server. */
  onSaved: (payload: AnalysisPayload) => void;
}): Autosave<string> & { savedText: string } {
  const saved = savedText(data, item);
  const edit = useAutosave<string>({
    key: ["analysis", projectId, item],
    saved,
    save: async (draft, base) => {
      try {
        onSaved(
          typeof item === "number"
            ? await saveChapterDigest(projectId, item, base, draft)
            : await saveAnalysisEdits(projectId, { [item]: base }, { [item]: draft }),
        );
        return draft;
      } catch (error) {
        if (!(error instanceof AnalysisConflict)) throw error;
        onSaved(error.latest);
        throw new SaveConflict(savedText(error.latest, item));
      }
    },
    pause: PROSE_PAUSE_MS,
    blocked,
    label,
  });
  return { ...edit, savedText: saved };
}
