import { useEffect, useId, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button, Notice, UiIcon } from "@wenyi/ui/primitives";
import { SettingsSection } from "@wenyi/ui/settings";
import { IpcErrorCodes } from "@wenyi/shared-schema";
import { useDesktopI18n } from "./i18n";
import { useCredentialSafety } from "./updateSafety";
import { ReleaseNotes } from "./ReleaseNotes";
import { TransferStatus } from "./TransferStatus";
import { ipcFailure } from "./ipcError";

type Action = "check" | "download" | "install";
type Status = {
  currentVersion: string;
  mode: "automatic" | "manual" | "unconfigured";
  phase: "idle" | "checking" | "current" | "available" | "downloading" | "ready" | "installing" | "error";
  version?: string;
  notes?: string;
  downloaded: number;
  total?: number;
  error?: "check_failed" | "download_failed" | "install_failed" | "busy" | "unavailable";
};
// Command code -> the label this page already knows how to render. The codes
// come from the shared registry that both ends use; the native mirror lives in
// apps/desktop/src/ipc_error.rs.
const SUCCESS_LABELS: Record<string, NonNullable<Status["error"]>> = {
  [IpcErrorCodes.updateBusy]: "busy",
  [IpcErrorCodes.updateUnavailable]: "unavailable",
  [IpcErrorCodes.updateCheckFailed]: "check_failed",
  [IpcErrorCodes.updateInstallFailed]: "install_failed",
};

function invoke<T>(command: string): Promise<T> {
  const native = (window as unknown as {
    __TAURI_INTERNALS__?: { invoke: <R>(command: string) => Promise<R> };
  }).__TAURI_INTERNALS__;
  if (!native) return Promise.reject("unavailable");
  return native.invoke<T>(command);
}

export function DesktopUpdates({ blocked, onInstalling }: {
  blocked: boolean; onInstalling: (value: boolean) => void;
}) {
  const { t } = useDesktopI18n();
  const ids = useId();
  const installId = `${ids}-install`;
  const confirmId = `${ids}-confirm`;
  const credentialsBlocked = useCredentialSafety();
  const [confirm, setConfirm] = useState(false);
  const [notesOpen, setNotesOpen] = useState(false);
  const [pending, setPending] = useState<Action>();
  const [installing, setInstalling] = useState(false);
  const [error, setError] = useState<Status["error"]>();
  const status = useQuery({
    queryKey: ["desktopUpdateStatus"],
    queryFn: () => invoke<Status>("desktop_update_status"),
    // Only a moving phase needs to be followed closely. A settled phase changes
    // solely when the user acts, and every action already refetches, so polling
    // it every second would spend IPC on a value that cannot differ.
    refetchInterval: (query) => {
      const phase = query.state.data?.phase;
      return phase === "checking" || phase === "downloading" || phase === "installing"
        ? 1000
        : 30_000;
    },
    retry: false,
  });
  const data = status.data;
  const locked = installing || data?.phase === "installing";
  useEffect(() => { onInstalling(locked); }, [locked, onInstalling]);
  const unsafe = blocked || credentialsBlocked;
  const active = pending !== undefined || locked || data?.phase === "checking" || data?.phase === "downloading";
  async function run(action: Action) {
    if (action === "install" && unsafe) return;
    setPending(action);
    setError(undefined);
    if (action === "install") { setInstalling(true); setConfirm(false); }
    try {
      await invoke(`desktop_update_${action}`);
      await status.refetch();
    } catch (failure) {
      // The native command reports a stable code; map it to the label the
      // settings page shows. An unknown code falls back to the action's own
      // failure label, which is what the old substring search did by default.
      const { code } = ipcFailure(failure);
      setError(SUCCESS_LABELS[code] ?? (action === "install" ? "install_failed"
        : action === "download" ? "download_failed" : "check_failed"));
      setInstalling(false);
    } finally { setPending(undefined); }
  }
  const failure = error || data?.error || (status.error ? "unavailable" : undefined);
  // Focus follows the inline confirmation: into it on open, back to Install on cancel.
  useEffect(() => {
    if (confirm) document.getElementById(confirmId)?.focus();
  }, [confirm, confirmId]);
  const cancelConfirm = () => {
    setConfirm(false);
    queueMicrotask(() => document.getElementById(installId)?.focus());
  };
  const moving = data?.phase === "checking" || data?.phase === "downloading" || data?.phase === "installing";
  const checking = pending === "check" || data?.phase === "checking";
  const downloading = pending === "download" || data?.phase === "downloading";
  return (
    <SettingsSection
      id="desktop-updates"
      title={t("updates.title")}
      meta={t("updates.currentVersion", { version: data?.currentVersion || "—" })}
    >
      <div className="desktop-panel" data-testid="desktop-updates">
        {data && moving ? (
          <TransferStatus
            label={t(`updates.${data.phase}`)}
            statusDetail={data.version ? t("updates.version", { version: data.version }) : undefined}
            transfer={data.phase === "downloading" ? { downloaded: data.downloaded, total: data.total } : {}}
          />
        ) : data && (
          <div className="desktop-status">
            <span role="status" className="desktop-status__label">{t(`updates.${data.phase}`)}</span>
            {data.version && <span className="desktop-status__detail">{t("updates.version", { version: data.version })}</span>}
          </div>
        )}
        {data?.mode !== "automatic" && <p className="desktop-hint">{t("updates.manual")}</p>}
        {failure && <Notice>{t(`updates.${failure}`)}</Notice>}
        <div className="desktop-actions">
          <Button icon={<UiIcon name="refresh" className="icon--sm" />}
            busy={checking} disabled={!checking && active} onClick={() => void run("check")}>
            {t(failure ? "updates.retry" : "updates.check")}
          </Button>
          {data?.mode === "automatic" && (data.phase === "available" || failure === "download_failed") && (
            <Button variant="primary" icon={<UiIcon name="download" className="icon--sm" />}
              busy={downloading} disabled={!downloading && active}
              onClick={() => void run("download")}>{t("updates.download")}</Button>
          )}
          {data?.mode === "automatic" && (data.phase === "ready" || failure === "busy" || failure === "install_failed") && (
            <Button variant="primary" id={installId} busy={locked} disabled={!locked && (active || unsafe)}
              onClick={() => setConfirm(true)}>{t("updates.install")}</Button>
          )}
          <Button variant="ghost" disabled={locked || !data?.version} onClick={() => setNotesOpen(true)}>
            {t("updates.viewNotes")}
          </Button>
        </div>
        {unsafe && <p className="desktop-hint" data-tone="warning">{t("updates.unsaved")}</p>}
        {confirm && (
          <div role="alertdialog" aria-label={t("updates.install")} aria-describedby={`${ids}-confirm-text`}
            className="desktop-confirm"
            onKeyDown={(event) => { if (event.key === "Escape" && !locked) cancelConfirm(); }}>
            <p id={`${ids}-confirm-text`} className="desktop-confirm__text">{t("updates.confirm")}</p>
            <div className="desktop-confirm__actions">
              <Button size="sm" disabled={locked} onClick={cancelConfirm}>{t("updates.cancel")}</Button>
              <Button size="sm" variant="primary" id={confirmId} disabled={active || unsafe}
                onClick={() => void run("install")}>{t("updates.confirmInstall")}</Button>
            </div>
          </div>
        )}
        <ReleaseNotes
          open={notesOpen}
          onClose={() => setNotesOpen(false)}
          version={data?.version}
          notes={data?.notes}
        />
      </div>
    </SettingsSection>
  );
}
