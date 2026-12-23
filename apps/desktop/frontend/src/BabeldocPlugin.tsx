import { useEffect, useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Notice } from "@wenyi/ui/primitives";
import { request } from "./transport";
import { TransferStatus } from "./TransferStatus";
import { translateDesktop, useDesktopI18n } from "./i18n";

type Status = {
  enabled: boolean;
  installed: boolean;
  supported: boolean;
  phase: "disabled" | "checking" | "runtime" | "models" | "unpacking" | "starting" | "ready" | "stopping" | "error";
  version: string | null;
  downloaded: number;
  total: number | null;
  error: "state_failed" | "interrupted" | "install_failed" | "start_failed" | null;
  latest_version: string | null;
  update_available: boolean;
  checking_update: boolean;
  updating: boolean;
  update_error: "check_failed" | "update_busy" | "update_failed" | "rollback_failed" | null;
};
type Operation = "enable" | "disable" | "check-update" | "update" | "cancel-update";
const pluginKey = ["desktopBabeldocPlugin"];
const endpoint = "/desktop/plugins/babeldoc";
type ActionFailure = Parameters<typeof translateDesktop>[1];
// The plugin router refuses actions with distinct sentences but no stable code
// yet, and every refusal shares HTTP 409. Reading a code first leaves room for
// the router to adopt one; until then the sentence is the only distinguisher,
// so an unrecognized refusal keeps the generic action message.
const actionFailures: [string, ActionFailure][] = [
  ["plugin_update_check_unavailable", "babeldoc.check_failed"],
  ["plugin_update_unavailable", "babeldoc.update_busy"],
  ["plugin_unsupported", "babeldoc.unsupported"],
  ["Plugin update check is unavailable", "babeldoc.check_failed"],
  ["Plugin update is unavailable", "babeldoc.update_busy"],
  ["BabelDOC is not available for this platform", "babeldoc.unsupported"],
];
/** The message a refused plugin action should show, from its refusal. */
function actionFailure(error: unknown): ActionFailure {
  if (typeof error !== "object" || error === null) return "babeldoc.action_failed";
  const candidate = error as { code?: unknown; detail?: unknown; message?: unknown };
  for (const value of [candidate.code, candidate.detail, candidate.message]) {
    const match = actionFailures.find(([text]) => value === text);
    if (match) return match[1];
  }
  return "babeldoc.action_failed";
}

/**
 * BabelDOC plugin body for the PDF settings section: status and actions on one
 * row, then notes, the update confirmation and failures under hairlines.
 */
export function BabeldocPlugin({ disabled }: { disabled: boolean }) {
  const { t } = useDesktopI18n();
  const client = useQueryClient();
  const ids = useId();
  const updateId = `${ids}-update`;
  const confirmId = `${ids}-confirm`;
  const [confirm, setConfirm] = useState(false);
  const query = useQuery({
    queryKey: pluginKey,
    queryFn: () => request<Status>(endpoint),
    // Setup and updates progress on their own; a settled plugin changes only
    // when the user acts, and each action writes the response back locally.
    refetchInterval: (query) =>
      query.state.data?.updating || query.state.data?.checking_update
        ? 1000
        : ["disabled", "ready", "error"].includes(query.state.data?.phase ?? "")
          ? 30_000
          : 1000,
    retry: false,
  });
  const action = useMutation({
    mutationFn: (operation: Operation) =>
      request<Status>(`${endpoint}/${operation}`, { method: "POST" }),
    onSuccess: (value) => { client.setQueryData(pluginKey, value); setConfirm(false); },
  });
  // Move focus into the confirmation when it opens; the update key takes it back on cancel.
  useEffect(() => {
    if (confirm) document.getElementById(confirmId)?.focus();
  }, [confirm, confirmId]);
  const cancelConfirm = () => {
    setConfirm(false);
    queueMicrotask(() => document.getElementById(updateId)?.focus());
  };
  const data = query.data;
  const active = data && (data.updating || !["disabled", "ready", "error"].includes(data.phase));
  const downloading = data?.phase === "runtime" || data?.phase === "models";
  const pending = action.isPending ? action.variables : undefined;
  // The pressed key shows it is working; every other key waits for it.
  const keyState = (operation: Operation, blocked = false) => ({
    busy: pending === operation,
    disabled: pending !== operation && (disabled || pending !== undefined || blocked),
  });
  const actions = (
    <>
      {data && !active && !data.checking_update && data.phase !== "ready" && (
        <Button size="sm" variant="primary" {...keyState("enable", !data.supported)}
          onClick={() => action.mutate("enable")}>
          {t(data.phase === "error" ? "babeldoc.retry" : data.installed ? "babeldoc.enable" : "babeldoc.download")}
        </Button>
      )}
      {data?.installed && !active && (
        <Button size="sm" {...keyState("check-update", !data.supported)}
          busy={pending === "check-update" || data.checking_update}
          onClick={() => action.mutate("check-update")}>
          {t(data.checking_update ? "babeldoc.checkingUpdate" : "babeldoc.checkUpdate")}
        </Button>
      )}
      {data?.update_available && !active && !data.checking_update && (
        <Button size="sm" variant="primary" id={updateId} {...keyState("update")}
          onClick={() => setConfirm(true)}>
          {t("babeldoc.update")}
        </Button>
      )}
      {data?.updating && (
        <Button size="sm" {...keyState("cancel-update")} onClick={() => action.mutate("cancel-update")}>
          {t("babeldoc.cancelUpdate")}
        </Button>
      )}
      {data?.enabled && !data.updating && (
        <Button size="sm" {...keyState("disable", data.phase === "stopping")}
          onClick={() => action.mutate("disable")}>
          {t(downloading ? "babeldoc.cancelDownload" : active ? "babeldoc.cancel" : "babeldoc.disable")}
        </Button>
      )}
      {query.error && (
        <Button size="sm" busy={query.isFetching} onClick={() => void query.refetch()}>
          {t("babeldoc.retry")}
        </Button>
      )}
    </>
  );
  const version = data?.version ? t("babeldoc.version", { version: data.version }) : undefined;
  const failure = action.error
    ? t(actionFailure(action.error))
    : data?.update_error ? t(`babeldoc.${data.update_error}`)
      : data?.error ? t(`babeldoc.${data.error}`)
        : query.error ? t("babeldoc.unavailable") : undefined;
  return (
    <div className="desktop-panel" data-testid="babeldoc-plugin">
      {/* Keep the action buttons mounted when polling changes the phase. */}
      <TransferStatus
        label={data && t(`babeldoc.${data.phase}`)}
        statusDetail={active ? undefined : version}
        transfer={data && active ? {
          downloaded: downloading ? data.downloaded : undefined,
          total: downloading ? data.total : undefined,
        } : undefined}
        actions={actions}
      />
      {active && version && <p className="desktop-panel__note">{version}</p>}
      {data?.latest_version && !data.checking_update && (
        <p role="status" className="desktop-panel__note">
          {t(data.update_available ? "babeldoc.availableVersion" : "babeldoc.current", {
            version: data.latest_version,
          })}
        </p>
      )}
      {confirm && data?.update_available && !data.updating && (
        <div role="alertdialog" aria-label={t("babeldoc.update")} aria-describedby={`${ids}-confirm-text`}
          className="desktop-confirm"
          onKeyDown={(event) => { if (event.key === "Escape" && pending !== "update") cancelConfirm(); }}>
          <p id={`${ids}-confirm-text`} className="desktop-confirm__text">
            {t("babeldoc.confirmUpdate", { version: data.latest_version })}
          </p>
          <div className="desktop-confirm__actions">
            <Button size="sm" onClick={cancelConfirm} disabled={pending === "update"}>
              {t("updates.cancel")}
            </Button>
            <Button size="sm" variant="primary" id={confirmId} {...keyState("update")}
              onClick={() => action.mutate("update")}>
              {t("babeldoc.confirmUpdateAction")}
            </Button>
          </div>
        </div>
      )}
      {data?.supported === false && <Notice tone="info">{t("babeldoc.unsupported")}</Notice>}
      {failure && <Notice>{failure}</Notice>}
    </div>
  );
}
