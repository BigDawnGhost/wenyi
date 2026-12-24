import type { ReactNode } from "react";
import { ProgressBar } from "@wenyi/ui/primitives";
import { formatBytes } from "@wenyi/ui/format";
import { SettingsActions, SettingsRow, SettingsRowDetail } from "@wenyi/ui/settings";
import { useDesktopI18n } from "./i18n";

/** Whole percent of a known transfer size, or undefined while the size is unknown. */
function transferPercent(downloaded: number | undefined, total: number | null | undefined) {
  if (total === undefined || total === null || total <= 0) return undefined;
  return Math.min(100, Math.floor(Math.max(0, downloaded ?? 0) / total * 100));
}

/**
 * Settings row of something Desktop downloads: its state and keys stay in one row, and the
 * progress of an active transfer appears below without remounting the keys.
 */
export function TransferStatus({ label, description, progressLabel, transfer, actions }: {
  label: ReactNode;
  description?: ReactNode;
  /** Names the progress bar. */
  progressLabel: string;
  transfer?: { downloaded?: number; total?: number | null };
  actions?: ReactNode;
}) {
  const { locale, t } = useDesktopI18n();
  const { downloaded, total } = transfer ?? {};
  const count = Math.max(0, downloaded ?? 0);
  const percent = transferPercent(downloaded, total);
  const size = (bytes: number) => (bytes === 0 ? "0 B" : formatBytes(bytes));
  return (
    <SettingsRow label={label} description={description}>
      <SettingsActions>{actions}</SettingsActions>
      {transfer && (
        <SettingsRowDetail>
          <ProgressBar label={progressLabel} value={percent} />
          {downloaded !== undefined && (
            <p className="desktop-hint text-tabular">
              {percent !== undefined
                ? `${new Intl.NumberFormat(locale, { style: "percent" }).format(percent / 100)} · ${size(count)} / ${formatBytes(total)}`
                : t("transfer.downloaded", { size: size(count) })}
            </p>
          )}
        </SettingsRowDetail>
      )}
    </SettingsRow>
  );
}
