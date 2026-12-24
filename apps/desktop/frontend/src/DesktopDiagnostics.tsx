import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button, Checkbox, Dialog, Notice, Select, UiIcon } from "@wenyi/ui/primitives";
import { SettingsActions, SettingsRow, SettingsRows, SettingsSection } from "@wenyi/ui/settings";
import { toast } from "@wenyi/ui/toast";
import { useDesktopI18n } from "./i18n";
import { diagnosticCommand, type DiagnosticStatus } from "./diagnostics";

type Range = "day" | "session" | "week";
const mebibytes = (bytes: number) => (bytes / 1048576).toFixed(1);

/** Opens the report dialog; `compact` is the short key of a settings row that already names it. */
export function DiagnosticExportButton({ compact = false }: { compact?: boolean }) {
  const { t } = useDesktopI18n();
  const [open, setOpen] = useState(false);
  const [range, setRange] = useState<Range>("day");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  async function save() {
    setBusy(true);
    setError(false);
    setSaved(null);
    try {
      const result = await diagnosticCommand<{ path: string } | null>("export", { range });
      if (result) setSaved(result.path);
    } catch { setError(true); }
    finally { setBusy(false); }
  }
  // An export in progress owns the dialog until it finishes or is canceled.
  const close = () => { if (!busy) setOpen(false); };
  return <>
    <Button size={compact ? "sm" : "md"} aria-label={compact ? t("diagnostics.export") : undefined}
      icon={<UiIcon name="download" className="icon--sm" />} onClick={() => setOpen(true)}>
      {t(compact ? "diagnostics.exportShort" : "diagnostics.export")}
    </Button>
    <Dialog open={open} onClose={close} title={t("diagnostics.export")} width={560} footer={<>
      {busy && <Button onClick={() => {
        void diagnosticCommand("cancel").catch(() => setError(true));
      }}>{t("diagnostics.cancel")}</Button>}
      <Button variant="primary" busy={busy} onClick={() => void save()}>{t("diagnostics.choose")}</Button>
    </>}>
      <div className="desktop-dialog">
        <p className="desktop-dialog__lead">{t("diagnostics.privacy")}</p>
        <div className="provider-field">
          <label className="provider-field__label" htmlFor="diagnostic-range">{t("diagnostics.range")}</label>
          <Select
            id="diagnostic-range"
            label={t("diagnostics.range")}
            value={range}
            disabled={busy}
            onValueChange={(value) => setRange(value as Range)}
            options={[
              { value: "day", label: t("diagnostics.day") },
              { value: "session", label: t("diagnostics.session") },
              { value: "week", label: t("diagnostics.week") },
            ]}
          />
        </div>
        <p className="desktop-dialog__text">{t("diagnostics.contents")}</p>
        <p className="desktop-hint">{t("diagnostics.partial")}</p>
        {busy && <p role="status" className="desktop-hint">{t("diagnostics.saving")}</p>}
        {error && <Notice>{t("diagnostics.failed")}</Notice>}
        {saved && <Notice tone="info"><span className="desktop-path">{t("diagnostics.saved", { path: saved })}</span></Notice>}
      </div>
    </Dialog>
  </>;
}

export function DesktopDiagnostics() {
  const { t } = useDesktopI18n();
  const [pending, setPending] = useState<string>();
  const [failed, setFailed] = useState(false);
  const status = useQuery({
    queryKey: ["desktopDiagnostics"],
    queryFn: () => diagnosticCommand<DiagnosticStatus>("status"),
    refetchInterval: query => (query.state.data?.detailSeconds ?? 0) > 0 ? 1000 : false,
    retry: false,
  });
  const data = status.data;
  const detailed = (data?.detailSeconds ?? 0) > 0;
  async function action(name: string, args?: Record<string, unknown>) {
    setPending(name);
    setFailed(false);
    try {
      await diagnosticCommand(name, args);
      await status.refetch();
    } catch { setFailed(true); }
    finally { setPending(undefined); }
  }
  async function copy() {
    setFailed(false);
    try {
      // Intentionally exclude directory, browser URL and platform/user-agent strings.
      const snapshot = await diagnosticCommand<DiagnosticStatus>("status");
      await navigator.clipboard.writeText(
        `Wenyi Desktop ${snapshot.version}\nError ID: ${snapshot.lastErrorId ?? "none"}\n` +
        `Log storage: ${snapshot.degraded ? "degraded" : "available"}\n` +
        `Dropped records: ${snapshot.dropped}\nDetailed logging: ${snapshot.detailSeconds > 0}`,
      );
      toast.success(t("diagnostics.copied"));
    } catch { setFailed(true); }
  }
  const busy = (name: string) => ({ busy: pending === name, disabled: pending !== undefined && pending !== name });
  return (
    <SettingsSection id="desktop-diagnostics" title={t("diagnostics.title")}>
      <SettingsRows>
        <SettingsRow label={t("diagnostics.location")}
          description={<span data-selectable>{data?.directory ?? "—"}</span>}>
          <SettingsActions>
            <Button size="sm" aria-label={t("diagnostics.open")} {...busy("open")}
              disabled={busy("open").disabled || !data?.directory}
              onClick={() => void action("open")}>{t("diagnostics.openShort")}</Button>
          </SettingsActions>
        </SettingsRow>
        <SettingsRow label={t("diagnostics.logs")} description={data && <>
          {t("diagnostics.size", { size: mebibytes(data.bytes) })}
          {data.dropped > 0 && <> · {t("diagnostics.dropped", { dropped: data.dropped })}</>}
          {data.foreignFiles > 0 && <span role="status" className="desktop-line">
            {t("diagnostics.foreign", { count: data.foreignFiles, size: mebibytes(data.foreignBytes) })}
          </span>}
        </>}>
          <SettingsActions>
            <button type="button" className="icon-button" aria-label={t("diagnostics.refresh")}
              title={t("diagnostics.refresh")} aria-busy={status.isFetching || undefined}
              disabled={pending !== undefined} onClick={() => void status.refetch()}>
              <UiIcon name="refresh" className="icon--sm" />
            </button>
            <Button size="sm" variant="danger-soft" aria-label={t("diagnostics.clear")} {...busy("clear")}
              onClick={() => void action("clear")}>{t("diagnostics.clearShort")}</Button>
          </SettingsActions>
        </SettingsRow>
        <SettingsRow label={t("diagnostics.detail")} htmlFor="detailed-logging"
          description={detailed ? t("diagnostics.remaining", { seconds: data?.detailSeconds }) : t("diagnostics.detailHelp")}>
          <Checkbox asSwitch id="detailed-logging" checked={detailed}
            aria-busy={pending === "detail" || undefined} disabled={pending !== undefined || !data}
            onCheckedChange={(enabled) => void action("detail", { enabled })} />
        </SettingsRow>
        <SettingsRow label={t("diagnostics.report")}
          description={data?.lastErrorId && <span data-selectable>{t("diagnostics.errorId", { id: data.lastErrorId })}</span>}>
          <SettingsActions>
            <Button size="sm" icon={<UiIcon name="copy" className="icon--sm" />} disabled={pending !== undefined}
              onClick={() => void copy()}>{t("diagnostics.copy")}</Button>
            <DiagnosticExportButton compact />
          </SettingsActions>
        </SettingsRow>
      </SettingsRows>
      {data?.degraded && <Notice>{t("diagnostics.degraded")}</Notice>}
      {(failed || status.error) && <Notice>{t("diagnostics.failed")}</Notice>}
    </SettingsSection>
  );
}
