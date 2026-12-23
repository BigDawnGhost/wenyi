import { useI18n } from "../../i18n";
import { Button } from "../Button/Button";
import { Dialog } from "../Dialog/Dialog";
import { UiIcon } from "../UiIcon/UiIcon";

export type TermDeleteDialogProps = {
  /** Sources about to be deleted; null keeps the dialog closed. */
  sources: string[] | null;
  deleting: boolean;
  onConfirm: () => void;
  onClose: () => void;
};

/** Confirmation before deleting one term or the selected terms; deletion cannot be undone. */
export function TermDeleteDialog({ sources, deleting, onConfirm, onClose }: TermDeleteDialogProps) {
  const { t } = useI18n();
  if (!sources) return null;
  const single = sources.length === 1;
  return (
    <Dialog
      open
      title={single ? t("library.delete.oneTitle") : t("library.delete.manyTitle", { count: sources.length })}
      onClose={() => {
        if (!deleting) onClose();
      }}
      width={440}
      footer={
        <>
          <Button variant="outline" size="sm" disabled={deleting} onClick={onClose}>{t("common.cancel")}</Button>
          <Button variant="danger" size="sm" busy={deleting} autoFocus icon={<UiIcon name="trash" className="icon--sm" />} onClick={onConfirm}>
            {t("library.delete.confirm")}
          </Button>
        </>
      }
    >
      <p className="text-body">
        {single ? t("library.delete.oneBody", { source: sources[0] }) : t("library.delete.manyBody", { count: sources.length })}
      </p>
    </Dialog>
  );
}
