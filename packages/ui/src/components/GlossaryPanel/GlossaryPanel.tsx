import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import { emptyTerm, lastPage, parseTermNotes, rowsPerPage, termTypeChoices, termTypeLabel, PAGE_SIZE } from "../../model/glossary";
import type { Conflict, GlossaryExportFormat, ResolveConflict, Term } from "../../model/types";
import { useAsync, useInvalidate } from "../../hooks/useAsync";
import { useDebouncedValue } from "../../hooks/useDebouncedValue";
import { useWorkflow } from "../../hooks/useWorkflow";
import { Badge } from "../Badge/Badge";
import { Button } from "../Button/Button";
import { EmptyState } from "../EmptyState/EmptyState";
import { GlossaryTools } from "../GlossaryTools/GlossaryTools";
import { ImportDialog } from "../ImportDialog/ImportDialog";
import { Input } from "../Field/Field";
import { Notice } from "../Notice/Notice";
import { SearchInput } from "../SearchInput/SearchInput";
import { Select } from "../Select/Select";
import { TermDeleteDialog } from "../TermDeleteDialog/TermDeleteDialog";
import { TermDialog } from "../TermDialog/TermDialog";
import { toast } from "../Toast/Toast";
import { UiIcon } from "../UiIcon/UiIcon";
import "./GlossaryPanel.css";

type TermDialogState = { term: Term; isNew: boolean } | null;

/**
 * Library → 术语: the project glossary as a uniform single-line list — source (with reading,
 * conflict badge and aliases), target, type, a clean note preview (extracted `[fact]` lines
 * parsed to their texts, full list on hover) and first chapter. Server-side search, type filter
 * and pagination sized to the list area; add/edit/delete, import, export and conflict
 * resolution write through the glossary API and are refused while a run owns the project.
 */
export function GlossaryPanel({ projectId }: { projectId: string }) {
  const { t } = useI18n();
  const invalidate = useInvalidate();
  const { busy } = useWorkflow(projectId);
  const writeBlocked = busy ? t("library.terms.busy") : undefined;

  const [query, setQuery] = useState("");
  const [type, setType] = useState("");
  const debouncedQuery = useDebouncedValue(query.trim(), 250);
  const filterKey = JSON.stringify([debouncedQuery, type]);
  const [pagination, setPagination] = useState({ filterKey, page: 0 });
  const page = pagination.filterKey === filterKey ? pagination.page : 0;
  const setPage = (next: number) => setPagination({ filterKey, page: next });

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [seenTypes, setSeenTypes] = useState<Set<string>>(new Set());
  const [termDialog, setTermDialog] = useState<TermDialogState>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<string[] | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [resolving, setResolving] = useState<number | null>(null);
  const [custom, setCustom] = useState<{ id: number; value: string } | null>(null);

  const menuRef = useRef<HTMLDivElement>(null);
  const areaRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  // The control that opened a dialog gets focus back when it closes (or the search field, when
  // that control went away with a deleted row).
  const opener = useRef<HTMLElement | null>(null);
  const rememberOpener = () => {
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  };
  const restoreFocus = () =>
    requestAnimationFrame(() => {
      const target = opener.current?.isConnected ? opener.current : searchRef.current;
      target?.focus();
    });

  // Rows per page follow the real list-area height. 0 means "not measured yet": the query waits
  // for the layout measurement so the first data render already uses the final row count.
  const [pageSize, setPageSize] = useState(0);
  const perPage = pageSize > 0 ? pageSize : PAGE_SIZE;

  const termsQuery = useQuery({
    queryKey: ["terms", projectId, debouncedQuery, type, page, pageSize],
    queryFn: ({ signal }) =>
      api.listTermsPage(
        projectId,
        { q: debouncedQuery || undefined, type: type || undefined, offset: page * pageSize, limit: pageSize },
        signal,
      ),
    enabled: Boolean(projectId) && pageSize > 0,
    placeholderData: keepPreviousData,
  });
  const conflictsState = useAsync<Conflict[]>(["conflicts", projectId], () => api.listConflicts(projectId), { enabled: Boolean(projectId) });

  // Wait for the conflicts query before measuring: the conflicts bar (when present) sits above
  // the list area, and measuring before it renders would pick a row count that then has to shrink.
  const conflictsReady = !conflictsState.loading;
  useLayoutEffect(() => {
    const area = areaRef.current;
    if (!area || !conflictsReady) return;
    const measure = () => {
      const styles = getComputedStyle(area);
      const rowHeight = Number.parseFloat(styles.getPropertyValue("--gl-row-height")) || 38;
      const headHeight = Number.parseFloat(styles.getPropertyValue("--gl-head-height")) || 30;
      const next = rowsPerPage(area.getBoundingClientRect().height, headHeight, rowHeight);
      setPageSize((prev) => (prev === next ? prev : next));
    };
    measure();
    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    observer?.observe(area);
    window.addEventListener("resize", measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [conflictsReady]);

  useEffect(() => {
    setSelected(new Set());
  }, [filterKey]);

  const pageData = termsQuery.data;
  const items = pageData?.items ?? [];
  const total = pageData?.total ?? 0;
  const pageCount = Math.max(1, Math.ceil(total / perPage));

  // Deleting the last rows of the last page moves back to the new last page.
  useEffect(() => {
    if (!pageData || termsQuery.isPlaceholderData) return;
    const last = lastPage(pageData.total, perPage);
    if (page > last) setPagination({ filterKey, page: last });
  }, [pageData, termsQuery.isPlaceholderData, page, perPage, filterKey]);

  // Custom types have no catalog endpoint; offer the ones this session has seen.
  useEffect(() => {
    if (!pageData) return;
    setSeenTypes((prev) => {
      const fresh = pageData.items.map((term) => term.type).filter((value) => value && !prev.has(value));
      return fresh.length ? new Set([...prev, ...fresh]) : prev;
    });
  }, [pageData]);

  useEffect(() => {
    if (!menuOpen) return;
    const onDown = (event: MouseEvent) => {
      if (!menuRef.current?.contains(event.target as Node)) setMenuOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [menuOpen]);

  const refresh = useCallback(() => invalidate(["terms", projectId], ["conflicts", projectId]), [invalidate, projectId]);
  const retry = () => {
    void termsQuery.refetch();
    conflictsState.reload();
  };

  const exportTerms = async (format: GlossaryExportFormat) => {
    setMenuOpen(false);
    setExporting(true);
    try {
      const saved = await api.downloadGlossary(projectId, format);
      if (saved) toast.success(t("export.savedTo", { path: saved.path }));
    } catch (error) {
      toast.error(errorMessage(error, t));
    } finally {
      setExporting(false);
    }
  };

  const openTerm = (term: Term, isNew: boolean) => {
    setMenuOpen(false);
    rememberOpener();
    setTermDialog({ term, isNew });
  };
  const closeTerm = () => {
    setTermDialog(null);
    restoreFocus();
  };

  const askDelete = (sources: string[]) => {
    if (writeBlocked || sources.length === 0) return;
    rememberOpener();
    setPendingDelete(sources);
  };
  const closeDelete = () => {
    setPendingDelete(null);
    restoreFocus();
  };

  // Batch delete reports partial success instead of collapsing to one failure: a refused term
  // must not hide the ones that were deleted, and it stays selected so it can be retried.
  const confirmDelete = async () => {
    const sources = pendingDelete;
    if (!sources || deleting) return;
    setDeleting(true);
    const results = await Promise.allSettled(sources.map((source) => api.deleteTerm(projectId, source)));
    const deleted = sources.filter((_, index) => results[index].status === "fulfilled");
    const failure = results.find((result): result is PromiseRejectedResult => result.status === "rejected")?.reason;
    setSelected((prev) => {
      const next = new Set(prev);
      for (const source of deleted) next.delete(source);
      return next;
    });
    setDeleting(false);
    closeDelete();
    void refresh();
    if (failure === undefined) toast.success(sources.length === 1 ? t("glossary.deleted") : t("glossary.selectedTermsDeleted"));
    else if (deleted.length === 0) toast.error(t("glossary.couldNotDeleteSelectedTerms", { error: errorMessage(failure, t) }));
    else {
      toast.error(
        t("glossary.couldNotDeleteSelectedTermsPartially", {
          deleted: deleted.length,
          failed: sources.length - deleted.length,
          error: errorMessage(failure, t),
        }),
      );
    }
  };

  const resolve = async (conflict: Conflict, body: ResolveConflict) => {
    if (resolving !== null || writeBlocked) return;
    setResolving(conflict.id);
    try {
      await api.resolveConflict(projectId, conflict.id, body);
      toast.success(t("glossary.conflictResolved"));
      setCustom((current) => (current?.id === conflict.id ? null : current));
      void refresh();
    } catch (error) {
      toast.error(errorMessage(error, t));
    } finally {
      setResolving(null);
    }
  };

  const toggleSelect = (source: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(source)) next.delete(source);
      else next.add(source);
      return next;
    });
  const toggleAll = () => {
    if (items.length === 0) return;
    setSelected((prev) => {
      const next = new Set(prev);
      if (items.every((term) => next.has(term.source))) items.forEach((term) => next.delete(term.source));
      else items.forEach((term) => next.add(term.source));
      return next;
    });
  };
  const changePage = (next: number) => {
    setSelected(new Set());
    setPage(Math.max(0, Math.min(pageCount - 1, next)));
  };

  const allSelected = items.length > 0 && items.every((term) => selected.has(term.source));
  const conflicts = conflictsState.data ?? [];
  const loadError = termsQuery.error || conflictsState.error;
  const loading = !pageData && !termsQuery.error;
  const filtered = Boolean(debouncedQuery || type);
  const typeOptions = [
    { value: "", label: t("library.terms.allTypes") },
    ...termTypeChoices([...seenTypes, type]).map((value) => ({ value, label: termTypeLabel(value, t) })),
  ];

  return (
    <div className="glossary-panel">
      {loadError ? (
        <Notice>
          <span>{errorMessage(loadError, t)}</span>{" "}
          <button type="button" className="link-btn" onClick={retry}>{t("common.retry")}</button>
        </Notice>
      ) : null}
      {writeBlocked ? <Notice tone="info">{writeBlocked}</Notice> : null}

      <div className="gl-toolbar">
        <div className="gl-search">
          <SearchInput
            ref={searchRef}
            aria-label={t("library.terms.search")}
            placeholder={t("library.terms.searchPlaceholder")}
            value={query}
            onValueChange={setQuery}
            clearLabel={t("library.terms.clearSearch")}
          />
        </div>
        <Select label={t("library.terms.typeFilter")} className="gl-type" value={type} onValueChange={setType} options={typeOptions} />
        <span className="gl-spacer" />
        {selected.size > 0 ? (
          <div className="gl-selection" role="status" aria-live="polite">
            <span className="gl-selection__count text-tabular">{t("library.terms.selected", { count: selected.size })}</span>
            <button type="button" className="link-btn" onClick={() => setSelected(new Set())}>{t("library.terms.clearSelection")}</button>
            <Button
              variant="outline"
              size="sm"
              disabled={Boolean(writeBlocked)}
              title={writeBlocked}
              icon={<UiIcon name="trash" className="icon--sm" />}
              onClick={() => askDelete([...selected])}
            >
              {t("library.terms.deleteSelected")}
            </Button>
          </div>
        ) : null}
      </div>

      {conflicts.length > 0 ? (
        <details className="gl-conflicts">
          <summary>
            <span className="gl-conflicts__icon" aria-hidden="true"><UiIcon name="alert" className="icon--sm" /></span>
            <span className="gl-conflicts__title">{t("library.conflicts.title")}</span>
            <span className="gl-conflicts__count text-tabular">{conflicts.length}</span>
            <UiIcon name="chevron-down" className="icon--sm gl-conflicts__caret" />
          </summary>
          <div className="gl-conflicts__body">
            {conflicts.map((conflict) => {
              const pending = resolving === conflict.id;
              const editing = custom?.id === conflict.id ? custom : null;
              const blocked = Boolean(writeBlocked) || (resolving !== null && !pending);
              return (
                <div key={conflict.id} className="conflict-row">
                  <div className="cf-main">
                    <span className="cf-src">{conflict.source}</span>
                    <span className="cf-meta">
                      {conflict.chapter != null ? `${t("library.chapterNumber", { chapter: conflict.chapter + 1 })} · ` : ""}
                      {t("library.conflicts.current")} <strong>{conflict.existing_target ?? "—"}</strong> · {t("library.conflicts.proposed")}{" "}
                      <strong>{conflict.proposed_target ?? "—"}</strong>
                      {conflict.note ? ` · ${conflict.note}` : ""}
                    </span>
                  </div>
                  {editing ? (
                    <form
                      className="conflict-actions"
                      onSubmit={(event) => {
                        event.preventDefault();
                        if (editing.value.trim()) void resolve(conflict, { decision: "custom", target: editing.value.trim() });
                      }}
                    >
                      <Input
                        className="cf-custom"
                        aria-label={t("library.conflicts.customLabel", { source: conflict.source })}
                        placeholder={t("library.conflicts.customPlaceholder")}
                        value={editing.value}
                        autoFocus
                        onChange={(event) => setCustom({ id: conflict.id, value: event.target.value })}
                        onKeyDown={(event) => {
                          if (event.key === "Escape") {
                            event.preventDefault();
                            setCustom(null);
                          }
                        }}
                      />
                      <Button type="submit" variant="primary" size="sm" busy={pending} disabled={blocked || !editing.value.trim()} title={writeBlocked}>
                        {t("library.conflicts.apply")}
                      </Button>
                      <button type="button" className="link-btn" disabled={pending} onClick={() => setCustom(null)}>{t("common.cancel")}</button>
                    </form>
                  ) : (
                    <div className="conflict-actions">
                      <button type="button" className="link-btn" onClick={() => { setQuery(conflict.source); setType(""); }}>
                        {t("library.conflicts.show")}
                      </button>
                      <button
                        type="button"
                        className="link-btn"
                        disabled={blocked}
                        title={writeBlocked}
                        onClick={() => setCustom({ id: conflict.id, value: conflict.proposed_target ?? conflict.existing_target ?? "" })}
                      >
                        {t("library.conflicts.custom")}
                      </button>
                      <Button variant="outline" size="sm" busy={pending} disabled={blocked} title={writeBlocked} onClick={() => void resolve(conflict, { decision: "current" })}>
                        {t("library.conflicts.keep", { target: conflict.existing_target ?? "—" })}
                      </Button>
                      <Button
                        variant="primary"
                        size="sm"
                        busy={pending}
                        disabled={blocked || !conflict.proposed_target}
                        title={writeBlocked}
                        onClick={() => void resolve(conflict, { decision: "proposed" })}
                      >
                        {t("library.conflicts.accept", { target: conflict.proposed_target ?? "—" })}
                      </Button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </details>
      ) : null}

      <div className="gl-list-area" ref={areaRef} aria-busy={termsQuery.isFetching || undefined}>
        {loading ? (
          <p className="text-body text-muted" role="status">{t("library.terms.loading")}</p>
        ) : items.length === 0 ? (
          pageData ? (
            <EmptyState
              icon="book"
              title={filtered ? t("library.terms.noMatches") : t("library.terms.empty")}
              hint={filtered ? t("library.terms.noMatchesHint") : t("library.terms.emptyHint")}
            />
          ) : null
        ) : (
          <div className="gl-list" role="table" aria-label={t("library.terms.table")}>
            <div className="gl-row gl-row--head" role="row">
              <span role="columnheader" className="gl-check-cell">
                <input type="checkbox" className="checkbox gl-check" aria-label={t("library.terms.selectPage")} checked={allSelected} onChange={toggleAll} />
              </span>
              <span role="columnheader">{t("library.terms.source")}</span>
              <span role="columnheader">{t("library.terms.target")}</span>
              <span role="columnheader" className="gl-col-type">{t("library.terms.type")}</span>
              <span role="columnheader">{t("library.terms.note")}</span>
              <span role="columnheader" className="gl-chapter">{t("library.terms.firstChapter")}</span>
            </div>
            {items.map((term) => {
              const notes = parseTermNotes(term.note);
              const aliases = term.aliases.length ? t("library.terms.aliasesTitle", { aliases: term.aliases.join("、") }) : "";
              const sourceTitle = [term.source, term.reading, aliases].filter(Boolean).join(" · ");
              return (
                <div
                  key={term.source}
                  className="gl-row"
                  role="row"
                  data-conflict={term.status === "conflict" ? "true" : undefined}
                  data-selected={selected.has(term.source) ? "true" : undefined}
                >
                  <span className="gl-check-cell" role="cell">
                    <input
                      type="checkbox"
                      className="checkbox gl-check"
                      checked={selected.has(term.source)}
                      aria-label={t("library.terms.selectOne", { source: term.source })}
                      onChange={() => toggleSelect(term.source)}
                    />
                  </span>
                  <span className="gl-cell gl-source" role="cell" title={sourceTitle}>
                    <span className="gl-source__name">{term.source}</span>
                    {term.reading ? <span className="gl-reading">{term.reading}</span> : null}
                    {term.status === "conflict" ? <Badge tone="warning">{t("library.status.conflict")}</Badge> : null}
                    {term.aliases.length ? <span className="gl-alias">= {term.aliases.join(" / ")}</span> : null}
                  </span>
                  <span className="gl-cell gl-target" role="cell" title={term.target}>{term.target}</span>
                  <span className="gl-cell gl-type" role="cell">{termTypeLabel(term.type, t)}</span>
                  <span className="gl-cell gl-note" role="cell" title={notes.length ? notes.join("\n") : undefined}>
                    {notes.length ? (
                      <>
                        <span className="gl-note__text">{notes[0]}</span>
                        {notes.length > 1 ? <span className="gl-note__count text-tabular">{notes.length}</span> : null}
                      </>
                    ) : (
                      <span className="gl-dash">—</span>
                    )}
                  </span>
                  <span className="gl-cell gl-chapter text-tabular" role="cell">{term.first_chapter == null ? "—" : term.first_chapter + 1}</span>
                  <span className="gl-cell gl-actions" role="cell">
                    <button
                      type="button"
                      className="icon-button gl-action"
                      aria-label={t("library.terms.editOne", { source: term.source })}
                      title={t("library.terms.editTitle")}
                      onClick={() => openTerm(term, false)}
                    >
                      <UiIcon name="edit" className="icon--sm" />
                    </button>
                    <button
                      type="button"
                      className="icon-button gl-action"
                      aria-label={t("library.terms.deleteOne", { source: term.source })}
                      title={writeBlocked ?? t("library.terms.deleteTitle")}
                      disabled={Boolean(writeBlocked)}
                      onClick={() => askDelete([term.source])}
                    >
                      <UiIcon name="trash" className="icon--sm" />
                    </button>
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div
        className="gl-pager"
        role="navigation"
        aria-label={t("library.terms.pages")}
        aria-hidden={pageData && total > 0 ? undefined : "true"}
        data-placeholder={pageData && total > 0 ? undefined : "true"}
      >
        <span className="text-caption text-muted text-tabular">
          {t("library.terms.pageStatus", { total, page: page + 1, pages: pageCount, size: perPage })}
        </span>
        <div className="cluster">
          <Button variant="outline" size="sm" disabled={page === 0} icon={<UiIcon name="chevron-left" className="icon--sm" />} onClick={() => changePage(page - 1)}>
            {t("library.terms.previous")}
          </Button>
          <Button variant="outline" size="sm" disabled={page >= pageCount - 1} onClick={() => changePage(page + 1)}>
            {t("library.terms.next")}
            <UiIcon name="chevron-right" className="icon--sm" />
          </Button>
        </div>
      </div>

      <GlossaryTools
        containerRef={menuRef}
        exportOpen={menuOpen}
        exporting={exporting}
        onToggleExport={() => setMenuOpen((value) => !value)}
        onCloseExport={() => setMenuOpen(false)}
        onExport={(format) => void exportTerms(format)}
        onImport={() => {
          setMenuOpen(false);
          rememberOpener();
          setImportOpen(true);
        }}
        onAdd={() => openTerm(emptyTerm(), true)}
        writeBlockedReason={writeBlocked}
      />

      <TermDialog
        projectId={projectId}
        term={termDialog?.term ?? null}
        isNew={termDialog?.isNew}
        readOnlyReason={writeBlocked}
        knownTypes={seenTypes}
        onClose={closeTerm}
        onSaved={(_saved, isNew) => {
          toast.success(isNew ? t("glossary.added") : t("glossary.updated"));
          void refresh();
          closeTerm();
        }}
      />
      <ImportDialog
        projectId={projectId}
        open={importOpen}
        blockedReason={writeBlocked}
        onClose={() => {
          setImportOpen(false);
          restoreFocus();
        }}
        onImported={(imported, conflicted) => {
          toast.success(
            conflicted > 0 ? t("library.import.doneWithConflicts", { count: imported, conflicts: conflicted }) : t("glossary.importedTerms", { count: imported }),
          );
          void refresh();
          setImportOpen(false);
          restoreFocus();
        }}
      />
      <TermDeleteDialog sources={pendingDelete} deleting={deleting} onConfirm={() => void confirmDelete()} onClose={closeDelete} />
    </div>
  );
}
