import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button, Dialog, Notice, Select, UiIcon } from "@wenyi/ui/primitives";
import { SettingsSection } from "@wenyi/ui/settings";
import { useDesktopI18n } from "./i18n";
import { diagnosticCommand, type DiagnosticStatus } from "./diagnostics";

type Range = "day" | "session" | "week";
const mebibytes = (bytes: number) => (bytes / 1048576).toFixed(1);

export function DiagnosticExportButton() {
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
    <Button icon={<UiIcon name="download" className="icon--sm" />} onClick={() => setOpen(true)}>
      {t("diagnostics.export")}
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
  const [copied, setCopied] = useState(false);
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
    setCopied(false);
    try {
      // Intentionally exclude directory, browser URL and platform/user-agent strings.
      const snapshot = await diagnosticCommand<DiagnosticStatus>("status");
      await navigator.clipboard.writeText(
        `Wenyi Desktop ${snapshot.version}\nError ID: ${snapshot.lastErrorId ?? "none"}\n` +
        `Log storage: ${snapshot.degraded ? "degraded" : "available"}\n` +
        `Dropped records: ${snapshot.dropped}\nDetailed logging: ${snapshot.detailSeconds > 0}`,
      );
      setCopied(true);
    } catch { setFailed(true); }
  }
  const busy = (name: string) => ({ busy: pending === name, disabled: pending !== undefined && pending !== name });
  return (
    <SettingsSection
      id="desktop-diagnostics"
      title={t("diagnostics.title")}
      actions={
        <button type="button" className="icon-button" aria-label={t("diagnostics.refresh")}
          title={t("diagnostics.refresh")} aria-busy={status.isFetching || undefined}
          disabled={pending !== undefined} onClick={() => void status.refetch()}>
          <UiIcon name="refresh" className="icon--sm" />
        </button>
      }
    >
      <div className="desktop-panel" data-testid="desktop-diagnostics">
        <p className="desktop-hint">{t("diagnostics.retention")}</p>
        {data && <ul className="desktop-facts">
          <li className="desktop-path">{t("diagnostics.location", { path: data.directory ?? "—" })}</li>
          <li>{t("diagnostics.size", { size: mebibytes(data.bytes), dropped: data.dropped })}</li>
          {data.foreignFiles > 0 && <li role="status" data-testid="diagnostics-foreign">
            {t("diagnostics.foreign", { count: data.foreignFiles, size: mebibytes(data.foreignBytes) })}
          </li>}
          {data.lastErrorId && <li className="desktop-path">{t("diagnostics.errorId", { id: data.lastErrorId })}</li>}
          {detailed && <li role="status">{t("diagnostics.remaining", { seconds: data.detailSeconds })}</li>}
        </ul>}
        {data?.degraded && <Notice>{t("diagnostics.degraded")}</Notice>}
        <div className="desktop-actions">
          <DiagnosticExportButton />
          <Button icon={<UiIcon name="copy" className="icon--sm" />} disabled={pending !== undefined}
            onClick={() => void copy()}>{t("diagnostics.copy")}</Button>
          <Button {...busy("detail")} disabled={busy("detail").disabled || !data}
            onClick={() => void action("detail", { enabled: !detailed })}>
            {t(detailed ? "diagnostics.stopDetail" : "diagnostics.detail")}
          </Button>
          <Button icon={<UiIcon name="folder" className="icon--sm" />} {...busy("open")}
            disabled={busy("open").disabled || !data?.directory}
            onClick={() => void action("open")}>{t("diagnostics.open")}</Button>
          <Button variant="danger-soft" icon={<UiIcon name="trash" className="icon--sm" />} {...busy("clear")}
            onClick={() => void action("clear")}>{t("diagnostics.clear")}</Button>
        </div>
        {copied && <p role="status" className="desktop-hint" data-tone="success">{t("diagnostics.copied")}</p>}
        {(failed || status.error) && <Notice>{t("diagnostics.failed")}</Notice>}
      </div>
    </SettingsSection>
  );
}
