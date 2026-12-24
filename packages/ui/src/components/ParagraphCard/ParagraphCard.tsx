import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { useHeldDraft, useStartDraft } from "../../hooks/useAutosave";
import { useI18n } from "../../i18n";
import { issueTypeLabel, type ChapterIssue } from "../../model/review";
import type { ReaderSegment } from "../../model/types";
import { Badge } from "../Badge/Badge";
import { ParagraphMenu, type ParagraphMenuItem } from "../ParagraphMenu/ParagraphMenu";
import { copyWithToast } from "./clipboard";
import { ParagraphDrafts } from "./ParagraphDrafts";
import { ParagraphEditor } from "./ParagraphEditor";
import { ParagraphHistory } from "./ParagraphHistory";
import { paragraphDraftKey } from "./useParagraphEdit";
import "./ParagraphCard.css";

type Option = "edit" | "history" | "drafts" | "issue";

export type ParagraphCardProps = {
  chapterIndex: number;
  segment: ReaderSegment;
  /** Paragraph count of the chapter, for the list position read to assistive tech. */
  total: number;
  issues: ChapterIssue[];
  sourceLang?: string;
  targetLang?: string;
  open: boolean;
  onToggle: () => void;
  /** Why the project refuses translation edits right now, or null when it accepts them. */
  editBlock: string | null;
  /** History and precision drafts exist only once the book is prepared. */
  inspectable: boolean;
  /** Re-read this paragraph's saved target (after a save or a conflict). */
  onRefresh: (index: number) => Promise<void>;
};

/**
 * One bilingual reading card: source / target serif columns. Clicking the text (or the review
 * strip) expands a drawer inside the card with translation editing, revision history with diff,
 * precision drafts, review issues and copy actions. Right-clicking the text opens the same
 * actions in a portal menu, including copying the source or the current selection.
 */
export function ParagraphCard({
  chapterIndex,
  segment,
  total,
  issues,
  sourceLang,
  targetLang,
  open,
  onToggle,
  editBlock,
  inspectable,
  onRefresh,
}: ParagraphCardProps) {
  const { t } = useI18n();
  const [option, setOption] = useState<Option>("history");
  const [copied, setCopied] = useState(false);
  const [menu, setMenu] = useState<{ x: number; y: number; selection: string } | null>(null);
  const pendingOption = useRef<Option | null>(null);
  const copiedTimer = useRef<number | undefined>(undefined);
  const draftKey = paragraphDraftKey(useActiveProjectId(), chapterIndex, segment.index);
  const startDraft = useStartDraft();
  const unsaved = useHeldDraft(draftKey);
  const closeMenu = useCallback(() => setMenu(null), []);

  const untranslated = segment.target === null;
  const blocked = editBlock ?? (untranslated ? t("workbench.editor.untranslated") : null);
  const firstIssue = issues[0];
  const position = segment.position + 1;

  // Every fresh expansion starts on the most relevant action for this paragraph, unless a menu
  // item asked for a specific one. An edit that could not be saved comes first.
  useEffect(() => {
    if (!open) return;
    const next = pendingOption.current ?? (unsaved ? "edit" : issues.length > 0 ? "issue" : inspectable ? "history" : "edit");
    pendingOption.current = null;
    setOption(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => () => window.clearTimeout(copiedTimer.current), []);

  const selectOption = (next: Option) => {
    setOption(next);
    if (!open) {
      pendingOption.current = next;
      onToggle();
    }
  };

  const copyTarget = async () => {
    if (!segment.target) return;
    if (await copyWithToast(segment.target, "workbench.copy.targetDone")) {
      setCopied(true);
      window.clearTimeout(copiedTimer.current);
      copiedTimer.current = window.setTimeout(() => setCopied(false), 1200);
    }
  };

  const onKeyActivate = (event: KeyboardEvent<HTMLElement>) => {
    if (event.target !== event.currentTarget) return;
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onToggle();
    }
  };

  const menuItems: ParagraphMenuItem[] = [
    { id: "edit", label: t("workbench.card.edit"), icon: "edit", onSelect: () => selectOption("edit") },
    ...(inspectable
      ? [
          { id: "history", label: t("workbench.card.history"), icon: "clock" as const, onSelect: () => selectOption("history") },
          { id: "drafts", label: t("workbench.card.drafts"), icon: "layers" as const, onSelect: () => selectOption("drafts") },
        ]
      : []),
    ...(issues.length > 0
      ? [{ id: "issue", label: t("workbench.card.issues"), icon: "alert" as const, onSelect: () => selectOption("issue") }]
      : []),
    { id: "sep", separator: true },
    ...(menu?.selection
      ? [{ id: "copy-selection", label: t("workbench.copy.selection"), icon: "copy" as const, onSelect: () => void copyWithToast(menu.selection, "workbench.copy.selectionDone") }]
      : []),
    {
      id: "copy-target",
      label: t("workbench.copy.target"),
      icon: "copy",
      disabled: !segment.target,
      onSelect: () => void copyWithToast(segment.target ?? "", "workbench.copy.targetDone"),
    },
    { id: "copy-source", label: t("workbench.copy.source"), icon: "copy", onSelect: () => void copyWithToast(segment.source, "workbench.copy.sourceDone") },
  ];

  // The option whose panel is showing is a plain current-state label, not a button: no key
  // surface, no hover, no theme colour. Only the other options are clickable keys.
  const renderOption = (kind: Option, label: string) =>
    option === kind ? (
      <span key={kind} className="bc-opt is-on" aria-current="true">{label}</span>
    ) : (
      <button key={kind} type="button" className="bc-opt bevel" onClick={() => selectOption(kind)}>{label}</button>
    );

  const issueSummary = firstIssue
    ? `${firstIssue.detail}${issues.length === 1 && firstIssue.suggestion ? t("workbench.card.suggestionInline", { suggestion: firstIssue.suggestion }) : ""}`
    : "";

  return (
    <div
      role="listitem"
      aria-posinset={position}
      aria-setsize={total || undefined}
      className={`bcard${open ? " is-open" : ""}`}
      id={`para-${segment.index}`}
      data-anchor={`para-${segment.index}`}
      data-open={open ? "true" : undefined}
      data-issue={issues.length > 0 ? "true" : undefined}
    >
      <div
        className="bc-texts"
        role="button"
        tabIndex={0}
        aria-expanded={open}
        aria-label={t("workbench.card.toggle", { number: position })}
        onClick={(event) => {
          // Finishing a text selection is not a click on the card.
          const selection = window.getSelection();
          if (selection && !selection.isCollapsed && event.currentTarget.contains(selection.anchorNode)) return;
          onToggle();
        }}
        onKeyDown={onKeyActivate}
        onContextMenu={(event) => {
          event.preventDefault();
          const selection = window.getSelection();
          const selected =
            selection && !selection.isCollapsed && event.currentTarget.contains(selection.anchorNode) ? selection.toString() : "";
          setMenu({ x: event.clientX, y: event.clientY, selection: selected });
        }}
      >
        <p className="bc-en" lang={sourceLang} data-reader-text>{segment.source}</p>
        <p className="bc-zh" lang={segment.target ? targetLang : undefined} data-reader-text>
          {untranslated ? (
            <span className="bc-untranslated">{t("workbench.card.untranslated")}</span>
          ) : segment.target === "" ? (
            <span className="bc-untranslated">{t("review.emptyTranslation")}</span>
          ) : (
            segment.target
          )}
        </p>
      </div>
      <span className="bc-hint" aria-hidden="true">{open ? t("workbench.card.collapseHint") : t("workbench.card.expandHint")}</span>
      {firstIssue ? (
        <div className="bc-issue-strip" role="button" tabIndex={0} aria-expanded={open} onClick={onToggle} onKeyDown={onKeyActivate}>
          <b>
            {issues.length > 1
              ? t("workbench.card.issueStripMany", { type: issueTypeLabel(firstIssue.type, t), count: issues.length })
              : t("workbench.card.issueStrip", { type: issueTypeLabel(firstIssue.type, t) })}
          </b>
          <span>{issueSummary}</span>
        </div>
      ) : null}

      {unsaved && !(open && option === "edit") ? (
        <button type="button" className="bc-issue-strip bc-unsaved" onClick={() => selectOption("edit")}>
          {t("workbench.card.unsaved")}
        </button>
      ) : null}

      {open ? (
        <div className="bc-drawer">
          <div className="bc-opts">
            {renderOption("edit", t("workbench.card.edit"))}
            {inspectable ? renderOption("history", t("workbench.card.history")) : null}
            {inspectable ? renderOption("drafts", t("workbench.card.drafts")) : null}
            {issues.length > 0 ? renderOption("issue", t("workbench.card.issues")) : null}
            <button type="button" className="bc-opt bevel" disabled={!segment.target} onClick={() => void copyTarget()}>
              {copied ? t("workbench.card.copied") : t("workbench.copy.target")}
            </button>
            <button type="button" className="bc-close" onClick={onToggle}>{t("workbench.card.collapse")}</button>
          </div>

          <div className="bc-panel">
            {option === "edit" ? (
              <ParagraphEditor chapterIndex={chapterIndex} segment={segment} targetLang={targetLang} blocked={blocked} onRefresh={onRefresh} />
            ) : null}

            {option === "issue"
              ? issues.length === 0
                ? <p className="bc-empty">{t("workbench.card.noIssues")}</p>
                : issues.map((issue, index) => (
                    <article key={issue.key ?? index} className="bc-issue-card">
                      <div className="bc-issue-head">
                        <Badge tone="warning">{issueTypeLabel(issue.type, t)}</Badge>
                        {issue.key ? <span className="text-caption text-faint text-code">{issue.key}</span> : null}
                      </div>
                      <p className="bc-issue-detail">{issue.detail || t("workbench.card.noDetail")}</p>
                      {issue.suggestion ? (
                        <p className="bc-suggestion"><span>{t("workbench.card.suggestion")}</span>{issue.suggestion}</p>
                      ) : null}
                    </article>
                  ))
              : null}

            {option === "history" && inspectable ? (
              <ParagraphHistory
                chapterIndex={chapterIndex}
                segment={segment}
                targetLang={targetLang}
                onUse={
                  blocked === null
                    ? (text) => {
                        startDraft(draftKey, segment.target, text);
                        selectOption("edit");
                      }
                    : undefined
                }
              />
            ) : null}

            {option === "drafts" && inspectable ? <ParagraphDrafts chapterIndex={chapterIndex} segment={segment} targetLang={targetLang} /> : null}
          </div>
        </div>
      ) : null}

      {menu ? (
        <ParagraphMenu label={t("workbench.card.menu")} x={menu.x} y={menu.y} items={menuItems} onClose={closeMenu} />
      ) : null}
    </div>
  );
}
