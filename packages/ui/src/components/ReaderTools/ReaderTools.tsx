import { useI18n } from "../../i18n";
import { ReaderPanel, type ReaderPanelKind } from "../ReaderPanel/ReaderPanel";
import { UiIcon } from "../UiIcon/UiIcon";
import "./ReaderTools.css";

export type ReaderToolsProps = {
  /** Which reader panel is currently open; each tool key opens its own panel. */
  panel: ReaderPanelKind | null;
  onOpenPanel: (kind: ReaderPanelKind) => void;
  onClosePanel: () => void;
  /** Review issues found in the active chapter; the filter key is only shown when this is > 0. */
  issueCount: number;
  filterIssue: boolean;
  onToggleFilter: () => void;
  /** Chapter digest from the style analysis; the digest key is only shown when present. */
  digest?: string;
};

/**
 * Floating tool keys on the right edge of the workbench. They live in the fixed view layer (a
 * sibling of the reader scroller), so they stay put while the chapter scrolls. Each is a raised
 * key that presses in while its panel is open: chapter directory, issue filter, chapter digest
 * and review record. The three panels open as ReaderPanels in the gutter left of these keys;
 * clicking the key of an already-open panel closes it again. The filter key toggles paragraph
 * filtering without touching any open panel.
 */
export function ReaderTools({ panel, onOpenPanel, onClosePanel, issueCount, filterIssue, onToggleFilter, digest }: ReaderToolsProps) {
  const { t } = useI18n();
  const filterLabel = filterIssue ? t("workbench.tools.showAll") : t("workbench.tools.filterIssues", { count: issueCount });
  const hasDigest = typeof digest === "string" && digest.trim().length > 0;
  const togglePanel = (kind: ReaderPanelKind) => {
    if (panel === kind) onClosePanel();
    else onOpenPanel(kind);
  };

  return (
    <div className="reader-tools" role="toolbar" aria-orientation="vertical" aria-label={t("workbench.tools.label")}>
      <button
        type="button"
        className="reader-tool bevel"
        aria-label={t("workbench.chapters.label")}
        aria-haspopup="dialog"
        aria-expanded={panel === "chapters"}
        title={t("workbench.chapters.label")}
        onClick={() => togglePanel("chapters")}
      >
        <UiIcon name="list" />
      </button>

      {issueCount > 0 ? (
        <button
          type="button"
          className="reader-tool bevel"
          aria-label={filterLabel}
          aria-pressed={filterIssue}
          title={filterLabel}
          onClick={onToggleFilter}
        >
          <UiIcon name="alert" />
          <span className="reader-tool__badge text-tabular" aria-hidden="true">{issueCount}</span>
        </button>
      ) : null}

      {hasDigest ? (
        <button
          type="button"
          className="reader-tool bevel"
          aria-label={t("workbench.tools.digest")}
          aria-haspopup="dialog"
          aria-expanded={panel === "digest"}
          title={t("workbench.tools.digest")}
          onClick={() => togglePanel("digest")}
        >
          <UiIcon name="book" />
        </button>
      ) : null}

      <button
        type="button"
        className="reader-tool bevel"
        aria-label={t("workbench.review.label")}
        aria-haspopup="dialog"
        aria-expanded={panel === "review"}
        title={t("workbench.review.label")}
        onClick={() => togglePanel("review")}
      >
        <UiIcon name="file" />
      </button>

      {panel === "digest" ? (
        <ReaderPanel label={t("workbench.tools.digest")} onClose={onClosePanel} className="reader-digest-panel">
          <div className="reader-digest-body">
            <h3 className="reader-digest-body__title">{t("workbench.tools.digest")}</h3>
            <p className="reader-digest-body__text">{hasDigest ? digest : t("workbench.tools.noDigest")}</p>
          </div>
        </ReaderPanel>
      ) : null}
    </div>
  );
}
