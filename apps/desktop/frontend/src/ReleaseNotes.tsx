import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Dialog } from "@wenyi/ui/primitives";
import { useDesktopI18n } from "./i18n";
import { remarkLocalizedReleaseNotes } from "./localizedReleaseNotes";

export function ReleaseNotes({ open, onClose, version, notes }: {
  open: boolean;
  onClose: () => void;
  version?: string;
  notes?: string;
}) {
  const { locale, t } = useDesktopI18n();
  return (
    <Dialog open={open} onClose={onClose} title={t("updates.notesTitle")} width={680}>
      <div className="desktop-dialog">
        {version && <p className="desktop-dialog__lead">{t("updates.version", { version })}</p>}
        <div lang={locale} className="release-notes">
          <Markdown
            skipHtml
            remarkRehypeOptions={{ footnoteLabel: t("updates.footnotes") }}
            remarkPlugins={[
              remarkGfm,
              [remarkLocalizedReleaseNotes, { locale, emptyMessage: t("updates.notesEmpty") }],
            ]}
            components={{
              // The native host denies external navigation. Keep notes read-only.
              a: ({ children }) => <span>{children}</span>,
              img: ({ alt }) => <span>{alt}</span>,
              table: ({ children }) => <div className="release-notes__table"><table>{children}</table></div>,
            }}
          >
            {notes || ""}
          </Markdown>
        </div>
      </div>
    </Dialog>
  );
}
