import { useEffect, useRef, type KeyboardEvent, type RefObject } from "react";
import { useI18n, type MessageKey } from "../../i18n";
import type { GlossaryExportFormat } from "../../model/types";
import { UiIcon } from "../UiIcon/UiIcon";
import "./GlossaryTools.css";

/** Every format the export endpoint accepts; the record type keeps this in step with the schema. */
const EXPORT_FORMATS: Record<GlossaryExportFormat, MessageKey> = {
  csv: "library.tools.exportCsv",
  json: "library.tools.exportJson",
  apkg: "library.tools.exportAnki",
};

export type GlossaryToolsProps = {
  /** Ref of the toolbar cluster, used by the panel to close the export menu on outside clicks. */
  containerRef: RefObject<HTMLDivElement | null>;
  exportOpen: boolean;
  /** An export download is in flight; the key ignores presses until it settles. */
  exporting: boolean;
  onToggleExport: () => void;
  onCloseExport: () => void;
  onExport: (format: GlossaryExportFormat) => void;
  onImport: () => void;
  onAdd: () => void;
  /** Set while the glossary refuses writes (a run is active); disables import and add. */
  writeBlockedReason?: string;
};

/**
 * Three floating raised keys on the right edge of the library terms view, matching ProgressTools
 * / ReaderTools / ConfigTools: export (opens the CSV/JSON/APKG menu to the left), import and add
 * term. They live outside the scrolling list so the actions stay reachable at any scroll position.
 */
export function GlossaryTools({
  containerRef,
  exportOpen,
  exporting,
  onToggleExport,
  onCloseExport,
  onExport,
  onImport,
  onAdd,
  writeBlockedReason,
}: GlossaryToolsProps) {
  const { t } = useI18n();
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (exportOpen) menuRef.current?.querySelector<HTMLButtonElement>("button")?.focus();
  }, [exportOpen]);

  const onMenuKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const items = [...(menuRef.current?.querySelectorAll<HTMLButtonElement>("button") ?? [])];
    const index = items.indexOf(document.activeElement as HTMLButtonElement);
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      onCloseExport();
      triggerRef.current?.focus();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      items[(index + step + items.length) % items.length]?.focus();
    }
  };

  return (
    <div ref={containerRef} className="glossary-tools" role="toolbar" aria-orientation="vertical" aria-label={t("library.tools.label")}>
      <div className="glossary-tool-wrap">
        <button
          ref={triggerRef}
          type="button"
          className="glossary-tool bevel"
          aria-label={t("library.tools.export")}
          aria-haspopup="menu"
          aria-expanded={exportOpen}
          aria-busy={exporting || undefined}
          title={t("library.tools.exportTitle")}
          onClick={() => {
            if (!exporting) onToggleExport();
          }}
        >
          <UiIcon name={exporting ? "spinner" : "upload"} />
        </button>
        {exportOpen ? (
          <div ref={menuRef} className="glossary-export__menu" role="menu" aria-label={t("library.tools.exportMenu")} onKeyDown={onMenuKeyDown}>
            {(Object.keys(EXPORT_FORMATS) as GlossaryExportFormat[]).map((format) => (
              <button
                key={format}
                type="button"
                role="menuitem"
                onClick={() => {
                  onExport(format);
                  triggerRef.current?.focus();
                }}
              >
                {t(EXPORT_FORMATS[format])}
              </button>
            ))}
          </div>
        ) : null}
      </div>
      <button
        type="button"
        className="glossary-tool bevel"
        aria-label={t("library.tools.import")}
        title={writeBlockedReason ?? t("library.tools.import")}
        disabled={Boolean(writeBlockedReason)}
        onClick={onImport}
      >
        <UiIcon name="download" />
      </button>
      <button
        type="button"
        className="glossary-tool bevel"
        aria-label={t("library.tools.add")}
        title={writeBlockedReason ?? t("library.tools.add")}
        disabled={Boolean(writeBlockedReason)}
        onClick={onAdd}
      >
        <UiIcon name="plus" />
      </button>
    </div>
  );
}
