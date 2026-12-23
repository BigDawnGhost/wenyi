import { useEffect, useState } from "react";
import { api } from "../../api";
import { Badge, type BadgeTone } from "../../components/Badge/Badge";
import { Button } from "../../components/Button/Button";
import { Checkbox, ProgressBar } from "../../components/Controls/Controls";
import { EmptyState } from "../../components/EmptyState/EmptyState";
import { Notice } from "../../components/Notice/Notice";
import { toast } from "../../components/Toast/Toast";
import { UiIcon } from "../../components/UiIcon/UiIcon";
import { useAsync, useInvalidate } from "../../hooks/useAsync";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { useWorkflow } from "../../hooks/useWorkflow";
import { useI18n, type MessageKey } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import { formatBytes } from "../../model/format";
import type { Capabilities, ExportFormat, ExportRecord, ProjectConfig, ProjectDetail } from "../../model/types";
import { platform } from "../../platform";
import {
  applicableOptions,
  automaticFormat,
  exportFileName,
  exportRequest,
  formatLabel,
  isExportInFlight,
  outputDefaults,
  type BilingualOrder,
  type OutputChoices,
} from "./exportPlan";
import "./ExportView.css";

const STATUS: Record<string, { tone: BadgeTone; label: MessageKey }> = {
  done: { tone: "success", label: "exportView.status.done" },
  pending: { tone: "info", label: "exportView.status.queued" },
  queued: { tone: "info", label: "exportView.status.queued" },
  running: { tone: "info", label: "exportView.status.running" },
  error: { tone: "danger", label: "exportView.status.failed" },
  failed: { tone: "danger", label: "exportView.status.failed" },
};

const ORDERS: { id: BilingualOrder; label: MessageKey }[] = [
  { id: "target_first", label: "exportView.order.targetFirst" },
  { id: "source_first", label: "exportView.order.sourceFirst" },
];

/** History polls while an export is queued or rendering, or while a native save is waiting for one. */
const POLL_MS = 2000;

/**
 * Export tab (#/export): a form card (format pills with an explicit automatic choice, edition
 * radio cards, bilingual order and writer options seeded from the project's `output.*`
 * configuration) beside the export history. The Web host queues the export and downloads the
 * finished file; a native host picks the destination first and saves when rendering finishes.
 */
export function ExportView() {
  const { t, locale } = useI18n();
  const projectId = useActiveProjectId();
  const invalidate = useInvalidate();
  const saveExport = platform().capabilities.saveExport;
  const enabled = Boolean(projectId);

  const project = useAsync<ProjectDetail>(["project", projectId], () => api.getProject(projectId), { enabled });
  const capabilities = useAsync<Capabilities>(["capabilities"], () => api.capabilities());
  const config = useAsync<ProjectConfig>(["config", projectId], () => api.getConfig(projectId), { enabled });
  const { busy } = useWorkflow(projectId);
  const [nativeSaving, setNativeSaving] = useState(false);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState("");
  const [downloading, setDownloading] = useState<number | null>(null);
  const [format, setFormat] = useState<ExportFormat | "">("");
  const [overrides, setOverrides] = useState<Partial<OutputChoices>>({});

  const [pollMs, setPollMs] = useState<number | false>(false);
  const exportsState = useAsync<ExportRecord[]>(["exports", projectId], () => api.listExports(projectId), {
    enabled,
    refetchInterval: pollMs,
  });
  const records = exportsState.data ?? [];
  const polling = nativeSaving || records.some(isExportInFlight);
  useEffect(() => setPollMs(polling ? POLL_MS : false), [polling]);

  const available = project.data?.output_formats ?? [];
  const offered = capabilities.data?.output_formats ?? available;
  const pdfBackends = capabilities.data?.pdf.export_backends ?? [];
  const chosen = format && available.includes(format) ? format : "";
  const automatic = project.data ? automaticFormat(project.data) : "";
  const resolved = chosen || automatic;
  const choices: OutputChoices = { ...outputDefaults(config.data?.effective), ...overrides };
  const applies = applicableOptions(resolved, choices.bilingual);
  const choose = (patch: Partial<OutputChoices>) => setOverrides((current) => ({ ...current, ...patch }));

  const blockedReason = !project.data
    ? undefined
    : available.length === 0
      ? t("error.sourceNotReady")
      : config.error
        ? errorMessage(config.error, t)
        : undefined;
  const ready = Boolean(project.data && config.data && available.length > 0 && !config.error);

  const create = async () => {
    if (!ready || creating) return;
    setCreating(true);
    setCreateError("");
    const options = exportRequest(chosen, resolved, choices);
    try {
      if (saveExport) {
        setNativeSaving(true);
        const saved = await saveExport(projectId, options);
        // null: the destination picker was dismissed, so no export was queued.
        if (saved) toast.success(t("export.savedTo", { path: saved.path }));
      } else {
        await api.createExport(projectId, options);
        toast.success(t("exportView.submitted"));
      }
    } catch (error) {
      const message = errorMessage(error, t);
      setCreateError(message);
      toast.error(message);
    } finally {
      setCreating(false);
      setNativeSaving(false);
      void invalidate(["exports", projectId]);
    }
  };

  const download = async (record: ExportRecord) => {
    if (downloading !== null) return;
    setDownloading(record.id);
    try {
      const saved = saveExport ? await saveExport(projectId, {}, record.id) : await api.downloadExport(projectId, record.id);
      if (saved) toast.success(t("export.savedTo", { path: saved.path }));
    } catch (error) {
      toast.error(errorMessage(error, t));
    } finally {
      setDownloading(null);
    }
  };

  const loadError = project.error || capabilities.error || exportsState.error;
  const retry = () => {
    project.reload();
    capabilities.reload();
    config.reload();
    exportsState.reload();
  };
  const formatDate = (iso: string | null | undefined) => {
    if (!iso) return "—";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return iso;
    return date.toLocaleString(locale, { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  };
  const unavailableTitle = (item: string) =>
    item === "pdf" ? t("exportView.pdfUnavailable", { backends: pdfBackends.join(" / ") || "BabelDOC" }) : t("exportView.formatUnavailable");

  return (
    <div className="view export-view">
      <div className="view-scroll">
        <div className="view-wrap export-panel">
          {loadError ? (
            <Notice>
              <span>{errorMessage(loadError, t)}</span>{" "}
              <button type="button" className="link-btn" onClick={retry}>{t("common.retry")}</button>
            </Notice>
          ) : null}
          {busy && ready ? <Notice tone="info">{t("exportView.runActive")}</Notice> : null}

          <div className="export-grid">
            <section className="card ov-usage export-form" aria-labelledby="export-form-title">
              <div className="ov-usage__head">
                <h3 className="card__title" id="export-form-title">{t("exportView.newExport")}</h3>
                <span className="card__meta">{t("exportView.defaultsMeta")}</span>
              </div>
              <div className="ov-usage__body">
                {blockedReason ? <Notice tone="info">{blockedReason}</Notice> : null}
                {createError ? <Notice>{createError}</Notice> : null}

                <div className="export-field">
                  <span className="export-field__label" id="export-format-label">{t("exportView.format")}</span>
                  <div className="export-formats" role="group" aria-labelledby="export-format-label">
                    <button
                      type="button"
                      className="export-format"
                      aria-pressed={chosen === ""}
                      title={automatic ? t("exportView.autoTitle", { format: formatLabel(automatic) }) : undefined}
                      onClick={() => setFormat("")}
                    >
                      {t("exportView.auto")}
                    </button>
                    {offered.map((item) => {
                      const usable = available.includes(item);
                      return (
                        <button
                          key={item}
                          type="button"
                          className="export-format"
                          aria-pressed={chosen === item}
                          disabled={!usable}
                          title={usable ? undefined : unavailableTitle(item)}
                          onClick={() => setFormat(item as ExportFormat)}
                        >
                          {formatLabel(item)}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="export-field">
                  <span className="export-field__label" id="export-edition-label">{t("exportView.edition")}</span>
                  <div className="export-edition" role="radiogroup" aria-labelledby="export-edition-label">
                    {([false, true] as const).map((bilingual) => (
                      <label key={String(bilingual)} className="export-edition__opt" data-checked={choices.bilingual === bilingual ? "true" : undefined}>
                        <input
                          type="radio"
                          name="export-edition"
                          className="checkbox"
                          checked={choices.bilingual === bilingual}
                          onChange={() => choose({ bilingual })}
                        />
                        <span className="export-edition__text">
                          <strong>{bilingual ? t("exportView.bilingual") : t("exportView.monolingual")}</strong>
                          <span>{bilingual ? t("exportView.bilingualHint") : t("exportView.monolingualHint")}</span>
                        </span>
                      </label>
                    ))}
                  </div>
                </div>

                {applies.order ? (
                  <div className="export-field">
                    <span className="export-field__label" id="export-order-label">{t("exportView.order")}</span>
                    <div className="export-formats" role="group" aria-labelledby="export-order-label">
                      {ORDERS.map((order) => (
                        <button
                          key={order.id}
                          type="button"
                          className="export-format"
                          aria-pressed={choices.order === order.id}
                          onClick={() => choose({ order: order.id })}
                        >
                          {t(order.label)}
                        </button>
                      ))}
                    </div>
                  </div>
                ) : null}

                <div className="export-options">
                  <Checkbox
                    checked={choices.aboutPage && applies.aboutPage}
                    disabled={!applies.aboutPage}
                    onCheckedChange={(aboutPage) => choose({ aboutPage })}
                    label={t("exportView.aboutPage")}
                  />
                  <Checkbox
                    checked={choices.preserveSourceStyle && applies.preserveSourceStyle}
                    disabled={!applies.preserveSourceStyle}
                    onCheckedChange={(preserveSourceStyle) => choose({ preserveSourceStyle })}
                    label={t("exportView.preserveStyle")}
                  />
                </div>

                <p className="export-hint">
                  {automatic ? t("exportView.autoHint", { format: formatLabel(automatic) }) : null}
                  {resolved === "pdf" && choices.bilingual ? <> {t("export.pdfBilingualLayout")}</> : null}
                  {!applies.preserveSourceStyle ? <> {t("exportView.preserveStyleHint")}</> : null}
                </p>

                {nativeSaving ? (
                  <div className="export-saving" role="status">
                    <span className="export-field__label">{t("export.saving")}</span>
                    <ProgressBar label={t("export.saving")} />
                  </div>
                ) : null}

                <div className="export-actions">
                  <Button
                    variant="primary"
                    size="sm"
                    busy={creating}
                    disabled={!ready}
                    title={blockedReason}
                    icon={<UiIcon name="download" className="icon--sm" />}
                    onClick={() => void create()}
                  >
                    {creating ? t("exportView.creating") : saveExport ? t("exportView.generateSave") : t("exportView.generate")}
                  </Button>
                </div>
              </div>
            </section>

            <section className="card ov-usage export-history" aria-labelledby="export-history-title">
              <div className="ov-usage__head">
                <h3 className="card__title" id="export-history-title">{t("exportView.history")}</h3>
                <span className="card__meta text-tabular">{records.length > 0 ? t("exportView.historyCount", { count: records.length }) : null}</span>
              </div>
              <div className="ov-usage__body">
                <p className="export-hint">{t("export.retentionHelp")}</p>
                {exportsState.loading ? (
                  <p className="text-body text-muted" role="status">{t("exportView.loading")}</p>
                ) : records.length === 0 ? (
                  <EmptyState icon="download" title={t("exportView.empty")} />
                ) : (
                  <ul className="export-records" aria-busy={exportsState.fetching || undefined}>
                    {records.map((record) => {
                      const status = STATUS[record.status];
                      const label = formatLabel(record.format);
                      const name = exportFileName(record.path) || t("exportView.unnamed", { format: label, id: record.id });
                      const done = record.status === "done";
                      const edition = record.options?.bilingual ? t("exportView.bilingual") : t("exportView.monolingual");
                      return (
                        <li key={record.id} className="export-record" data-status={record.status}>
                          <span className="export-record__fmt" aria-hidden="true">{label}</span>
                          <span className="export-record__main">
                            <span className="export-record__name" title={record.path ?? name}>{name}</span>
                            <span className="export-record__meta">
                              {edition} · <span className="text-tabular">{formatBytes(record.size)}</span> ·{" "}
                              <span className="text-tabular">{formatDate(record.created_at)}</span>
                            </span>
                            {record.error ? <span className="export-record__error">{record.error}</span> : null}
                          </span>
                          <Badge tone={status?.tone ?? "neutral"}>{status ? t(status.label) : record.status}</Badge>
                          <button
                            type="button"
                            className="icon-button export-record__download"
                            aria-label={saveExport ? t("exportView.saveAs", { name }) : t("exportView.download", { name })}
                            title={done ? (saveExport ? t("export.saveAs") : t("export.download")) : t("exportView.notReady")}
                            aria-busy={downloading === record.id || undefined}
                            disabled={!done || (downloading !== null && downloading !== record.id)}
                            onClick={() => void download(record)}
                          >
                            <UiIcon name={downloading === record.id ? "spinner" : "download"} className="icon--sm" />
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            </section>
          </div>
        </div>
      </div>
    </div>
  );
}
