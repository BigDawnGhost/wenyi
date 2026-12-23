import { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useI18n } from "@wenyi/ui/i18n";
import { Button, Notice, Select } from "@wenyi/ui/primitives";
import { SettingsRow, SETTINGS_CONTROL_CLASSNAME } from "@wenyi/ui/settings";
import { toast } from "@wenyi/ui/toast";
import { useDesktopI18n } from "./i18n";

const defaultZoom = 100;
const presets = [80, 90, defaultZoom, 110, 125] as const;
type ZoomPercent = typeof presets[number];
const zoomKey = ["desktopInterfaceZoom"] as const;

async function interfaceZoom(percent?: ZoomPercent): Promise<ZoomPercent | null> {
  const native = (window as unknown as {
    __TAURI_INTERNALS__?: {
      invoke: (command: string, args?: { percent: ZoomPercent }) => Promise<unknown>;
    };
  }).__TAURI_INTERNALS__;
  if (!native) throw new Error("Native interface zoom is unavailable");
  const value = await native.invoke("desktop_interface_zoom", percent === undefined ? undefined : { percent });
  if (value === null) return null;
  const preset = presets.find(option => option === value);
  if (preset !== undefined) return preset;
  throw new Error("Invalid native interface zoom response");
}

function useApplyZoom(reportError?: () => void) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (percent: ZoomPercent) => interfaceZoom(percent),
    networkMode: "always",
    // The shortcut and settings row must apply changes in the order requested.
    scope: { id: zoomKey[0] },
    onError: () => {
      reportError?.();
      return client.invalidateQueries({ queryKey: zoomKey });
    },
    onSuccess: async (percent) => {
      await client.cancelQueries({ queryKey: zoomKey });
      client.setQueryData(zoomKey, percent);
    },
  });
}

export function useInterfaceZoomReset() {
  const { t } = useDesktopI18n();
  const { mutate } = useApplyZoom(() => toast.error(t("zoom.failed")));
  useEffect(() => {
    function reset(event: KeyboardEvent) {
      if (event.key !== "0" || event.ctrlKey === event.metaKey ||
          event.altKey || event.shiftKey || event.repeat || event.isComposing) return;
      event.preventDefault();
      mutate(defaultZoom);
    }
    // Reset must work even when the settings route is not mounted or an overlay has focus.
    window.addEventListener("keydown", reset, true);
    return () => window.removeEventListener("keydown", reset, true);
  }, [mutate]);
}

export function InterfaceZoomSettings() {
  const { t } = useDesktopI18n();
  const { t: common } = useI18n();
  const preference = useQuery({
    queryKey: zoomKey,
    queryFn: () => interfaceZoom(),
    networkMode: "always",
    retry: false,
    staleTime: Infinity,
  });
  const change = useApplyZoom();
  const current = preference.data;
  if (current === null) return null;

  const options = presets.map(percent => ({ value: String(percent), label: `${percent}%` }));
  return (
    <SettingsRow label={t("zoom.setting")} htmlFor="interface-zoom" description={t("zoom.help")}>
      <Select
        id="interface-zoom"
        label={t("zoom.setting")}
        className={SETTINGS_CONTROL_CLASSNAME}
        disabled={current === undefined}
        // Until the live scale is read, the trigger names no preset.
        value={current === undefined ? "" : String(current)}
        options={current === undefined ? [{ value: "", label: "—" }, ...options] : options}
        onValueChange={(value) => {
          const percent = presets.find(option => String(option) === value);
          if (percent !== undefined) change.mutate(percent);
        }}
      />
      {(preference.isError || change.isError) && <div className="desktop-row-detail">
        {preference.isError ? <Notice>
          <span>{t("zoom.readFailed")}</span>{" "}
          <Button size="sm" variant="ghost" busy={preference.isFetching}
            onClick={() => void preference.refetch()}>{common("common.retry")}</Button>
        </Notice> : <Notice>{t("zoom.failed")}</Notice>}
      </div>}
    </SettingsRow>
  );
}
