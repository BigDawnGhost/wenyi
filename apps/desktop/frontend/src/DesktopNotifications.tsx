import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button, Checkbox, Dialog, Notice } from "@wenyi/ui/primitives";
import { SettingsRow } from "@wenyi/ui/settings";
import { useDesktopI18n } from "./i18n";
import {
  notificationPermission,
  notificationPreferenceKey,
  setNotificationsEnabled,
  useNotificationPreference,
  type NotificationPermission,
} from "./notifications";

export function NotificationSettings() {
  const { t } = useDesktopI18n();
  const queryClient = useQueryClient();
  const preference = useNotificationPreference();
  const save = useMutation({
    mutationFn: setNotificationsEnabled,
    onSuccess: (enabled: boolean) => queryClient.setQueryData(notificationPreferenceKey, enabled),
  });

  // Failures wrap under the row so the hairline rhythm of the section is kept.
  return (
    <SettingsRow
      label={t("notifications.setting")}
      htmlFor="status-notifications"
      description={t("notifications.settingHelp")}
    >
      <Checkbox
        asSwitch
        id="status-notifications"
        checked={(save.isPending ? save.variables : preference.data) ?? false}
        aria-busy={save.isPending || undefined}
        disabled={preference.data === undefined || preference.isFetching || save.isPending}
        onCheckedChange={(enabled) => save.mutate(enabled)}
      />
      {(preference.error || save.error) && <div className="desktop-row-detail">
        {preference.error && <Notice>
          <span>{t("notifications.loadFailed")}</span>{" "}
          <Button size="sm" variant="ghost" busy={preference.isFetching}
            onClick={() => void preference.refetch()}>{t("notifications.retry")}</Button>
        </Notice>}
        {save.error && <Notice>{t("notifications.saveFailed")}</Notice>}
      </div>}
    </SettingsRow>
  );
}

/** Explain permission before asking the OS; task completion must never prompt. */
export function NotificationPermissionPrompt() {
  const { t } = useDesktopI18n();
  const { data: enabled } = useNotificationPreference();
  const [open, setOpen] = useState(false);
  const [permission, setPermission] = useState<NotificationPermission>("not_determined");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!enabled) {
      setOpen(false);
      return;
    }
    let active = true;
    void notificationPermission().then(result => {
      if (active && result === "not_determined") setOpen(true);
    }).catch(() => {});
    return () => { active = false; };
  }, [enabled]);

  async function allow() {
    setBusy(true);
    try {
      const result = await notificationPermission(true);
      setPermission(result);
      if (result === "granted" || result === "not_required") setOpen(false);
    } catch { setPermission("unavailable"); }
    finally { setBusy(false); }
  }
  // The system prompt owns the decision while it is open.
  const close = () => { if (!busy) setOpen(false); };

  return <Dialog open={open} onClose={close} title={t("notifications.title")} width={460} footer={<>
    <Button disabled={busy} onClick={close}>
      {t(permission === "denied" ? "notifications.close" : "notifications.later")}
    </Button>
    {permission !== "denied" && <Button variant="primary" busy={busy} onClick={() => void allow()}>
      {t("notifications.allow")}
    </Button>}
  </>}>
    <div className="desktop-dialog">
      <p className="desktop-dialog__lead">{t("notifications.privacy")}</p>
      {permission === "denied" && <Notice tone="info">{t("notifications.denied")}</Notice>}
      {permission === "unavailable" && <Notice>{t("notifications.failed")}</Notice>}
    </div>
  </Dialog>;
}
