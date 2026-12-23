import { Badge } from "../../components/Badge/Badge";
import { useI18n } from "../../i18n";

/** Marks a card whose fields hold changes the save bar has not saved yet. */
export function UnsavedBadge({ show }: { show: boolean }) {
  const { t } = useI18n();
  return show ? <Badge tone="warning">{t("globalSettings.unsaved")}</Badge> : null;
}
