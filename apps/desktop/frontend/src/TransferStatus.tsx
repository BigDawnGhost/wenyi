import type { ReactNode } from "react";
import { ProgressBar } from "@wenyi/ui/primitives";
import { formatBytes } from "@wenyi/ui/format";
import { useDesktopI18n } from "./i18n";

/** Whole percent of a known transfer size, or undefined while the size is unknown. */
function transferPercent(downloaded: number | undefined, total: number | null | undefined) {
  if (total === undefined || total === null || total <= 0) return undefined;
  return Math.min(100, Math.floor(Math.max(0, downloaded ?? 0) / total * 100));
}

/** Keep status and actions in one row whether or not a transfer is active. */
export function TransferStatus({ label, statusDetail, transfer, actions }: {
  label: string | undefined;
  statusDetail?: string;
  transfer?: { downloaded?: number; total?: number | null };
  actions?: ReactNode;
}) {
  const { locale, t } = useDesktopI18n();
  const { downloaded, total } = transfer ?? {};
  const count = Math.max(0, downloaded ?? 0);
  const percent = transferPercent(downloaded, total);
  const size = (bytes: number) => (bytes === 0 ? "0 B" : formatBytes(bytes));
  return (
    <div className="transfer-status" data-slot={transfer ? "transfer-progress" : undefined}>
      <div className="transfer-status__row">
        <div className="transfer-status__text">
          {statusDetail && <span>{statusDetail}</span>}
          {label && (
            <span role="status" className="transfer-status__label" data-active={transfer ? "true" : undefined}>
              {label}
            </span>
          )}
        </div>
        <div className="transfer-status__actions">
          {percent !== undefined && (
            <span className="transfer-status__percent">
              {new Intl.NumberFormat(locale, { style: "percent" }).format(percent / 100)}
            </span>
          )}
          {actions}
        </div>
      </div>
      {transfer && <ProgressBar label={label ?? ""} value={percent} />}
      {downloaded !== undefined && (
        <p className="transfer-status__bytes">
          {percent !== undefined
            ? `${size(count)} / ${formatBytes(total)}`
            : t("transfer.downloaded", { size: size(count) })}
        </p>
      )}
    </div>
  );
}
