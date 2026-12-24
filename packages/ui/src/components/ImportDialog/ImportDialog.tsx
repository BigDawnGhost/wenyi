import { useEffect, useRef, useState, type DragEvent } from "react";
import { api } from "../../api";
import {
  GlossaryFileError,
  MAX_GLOSSARY_IMPORT_BYTES,
  MAX_GLOSSARY_IMPORT_MIB,
  glossaryImportBody,
  importConflicts,
  lookupBatches,
  parseGlossaryFile,
  selectImported,
  type GlossaryFileProblem,
  type ImportConflict,
} from "../../api/glossary-import";
import { useI18n, type MessageKey } from "../../i18n";
import { errorMessage, isErrorEnvelope } from "../../lib/error-codes";
import type { Term } from "../../model/types";
import { Button } from "../Button/Button";
import { Dialog } from "../Dialog/Dialog";
import { Notice } from "../Notice/Notice";
import { UiIcon } from "../UiIcon/UiIcon";
import "./ImportDialog.css";

const STEPS: { id: Step; label: MessageKey }[] = [
  { id: "pick", label: "library.import.stepPick" },
  { id: "preview", label: "library.import.stepPreview" },
  { id: "importing", label: "library.import.stepConfirm" },
];

const FILE_PROBLEMS: Record<GlossaryFileProblem, MessageKey> = {
  "unclosed-quote": "glossary.unclosedQuoteInCsv",
  "invalid-json": "glossary.couldNotParseJson",
  "not-a-list": "glossary.theTermFileMustBeAList",
  empty: "glossary.theFileIsEmptyOrHasAn",
};

type Step = "pick" | "preview" | "importing";
type Parsed = { name: string; items: Partial<Term>[]; conflicts: ImportConflict[] };

export type ImportDialogProps = {
  projectId: string;
  open: boolean;
  /** Explanation shown while the glossary refuses writes; the import key stays disabled. */
  blockedReason?: string;
  onClose: () => void;
  /** Called after a successful import with the imported and conflicting counts. */
  onImported: (imported: number, conflicts: number) => void;
};

const readText = (file: File) =>
  new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.onabort = () => reject(reader.error);
    reader.readAsText(file);
  });

/**
 * Glossary import dialog (three-step flow): choose or drop a CSV/JSON file, preview the entries
 * that already exist (overwrite or skip each), then import. Every read is checked against the
 * request limit before anything is sent; failures stay in the dialog so another file can be tried.
 */
export function ImportDialog({ open, ...rest }: ImportDialogProps) {
  if (!open) return null;
  return <ImportDialogBody {...rest} />;
}

function ImportDialogBody({ projectId, blockedReason, onClose, onImported }: Omit<ImportDialogProps, "open">) {
  const { t } = useI18n();
  const [step, setStep] = useState<Step>("pick");
  const [checking, setChecking] = useState(false);
  const [parsed, setParsed] = useState<Parsed | null>(null);
  const [error, setError] = useState("");
  const [dragging, setDragging] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  // Each chosen file starts a new attempt; answers for an older attempt are ignored.
  const attempt = useRef(0);
  useEffect(() => () => void attempt.current++, []);

  const tooLarge = () => t("glossary.importRequestTooLarge", { limit: MAX_GLOSSARY_IMPORT_MIB });

  const choose = async (file: File) => {
    const current = ++attempt.current;
    setError("");
    setParsed(null);
    setStep("pick");
    if (file.size > MAX_GLOSSARY_IMPORT_BYTES) {
      setError(t("glossary.importFileTooLarge", { limit: MAX_GLOSSARY_IMPORT_MIB }));
      return;
    }
    setChecking(true);
    try {
      const text = await readText(file).catch(() => {
        throw new Error(t("glossary.couldNotReadFile"));
      });
      const items = parseGlossaryFile(file.name, text);
      if (glossaryImportBody(items) === null) throw new Error(tooLarge());
      // Look up only the imported sources, across every page and regardless of list filters.
      const existing: Term[] = [];
      for (const batch of lookupBatches(items)) {
        try {
          existing.push(...(await api.lookupTerms(projectId, batch)));
        } catch (failure) {
          throw new Error(t("glossary.couldNotCheckTerms", { error: errorMessage(failure, t) }));
        }
        if (current !== attempt.current) return;
      }
      if (current !== attempt.current) return;
      setParsed({ name: file.name, items, conflicts: importConflicts(items, existing) });
      setStep("preview");
    } catch (failure) {
      if (current !== attempt.current) return;
      setError(failure instanceof GlossaryFileError ? t(FILE_PROBLEMS[failure.problem]) : errorMessage(failure, t));
    } finally {
      if (current === attempt.current) setChecking(false);
    }
  };

  const confirm = async () => {
    if (!parsed || step !== "preview" || blockedReason) return;
    const selected = selectImported(parsed.items, parsed.conflicts);
    if (selected.length === 0) {
      onImported(0, 0);
      return;
    }
    const body = glossaryImportBody(selected);
    if (body === null) {
      setError(tooLarge());
      return;
    }
    const current = ++attempt.current;
    setStep("importing");
    setError("");
    try {
      const result = await api.importGlossary(projectId, body);
      if (current !== attempt.current) return;
      onImported(result.imported, result.conflicts ?? 0);
    } catch (failure) {
      if (current !== attempt.current) return;
      const status = isErrorEnvelope(failure) ? failure.status : undefined;
      const reason = status === 413 ? tooLarge() : errorMessage(status === 422 ? { code: "validation_failed" } : failure, t);
      setError(t("glossary.couldNotImportTerms", { error: reason }));
      setStep("preview");
    }
  };

  const toggle = (source: string) =>
    setParsed((current) =>
      current && {
        ...current,
        conflicts: current.conflicts.map((conflict) => (conflict.source === source ? { ...conflict, overwrite: !conflict.overwrite } : conflict)),
      },
    );

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    const file = event.dataTransfer.files?.[0];
    if (file && step !== "importing") void choose(file);
  };

  const importing = step === "importing";
  const count = parsed ? selectImported(parsed.items, parsed.conflicts).length : 0;
  const currentStep = STEPS.findIndex((item) => item.id === step);

  return (
    <Dialog
      open
      title={t("library.import.title")}
      onClose={() => {
        if (!importing) onClose();
      }}
      width={600}
      footer={
        <>
          <Button variant="outline" size="sm" disabled={importing} onClick={onClose}>{t("common.cancel")}</Button>
          <Button
            variant="primary"
            size="sm"
            busy={importing}
            disabled={!parsed || Boolean(blockedReason)}
            title={blockedReason}
            icon={<UiIcon name="upload" className="icon--sm" />}
            onClick={() => void confirm()}
          >
            {parsed ? t("library.import.confirmCount", { count }) : t("library.import.confirm")}
          </Button>
        </>
      }
    >
      <ol className="import-steps" aria-label={t("library.import.steps")}>
        {STEPS.map((item, index) => (
          <li key={item.id} data-current={index === currentStep ? "true" : undefined} aria-current={index === currentStep ? "step" : undefined}>
            <span className="import-steps__num text-tabular">{index + 1}</span>
            <span>{t(item.label)}</span>
          </li>
        ))}
      </ol>

      {blockedReason ? <Notice tone="info">{blockedReason}</Notice> : null}
      {error ? <Notice>{error}</Notice> : null}

      <div
        className="import-drop"
        data-dragging={dragging ? "true" : undefined}
        onDragOver={(event) => {
          event.preventDefault();
          if (!importing) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
      >
        <span className="import-drop__icon" aria-hidden="true"><UiIcon name={checking ? "spinner" : "upload"} /></span>
        <span className="import-drop__text">
          <span className="import-drop__hint" role={checking ? "status" : undefined}>
            {checking ? t("glossary.checkingTerms") : parsed ? parsed.name : t("library.import.dropHint")}
          </span>
          <span className="import-drop__formats">
            {parsed ? t("library.import.parsedCount", { count: parsed.items.length }) : t("library.import.formats", { limit: MAX_GLOSSARY_IMPORT_MIB })}
          </span>
        </span>
        <input
          ref={fileRef}
          type="file"
          accept=".csv,.json,text/csv,application/json"
          hidden
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) void choose(file);
          }}
        />
        <Button
          variant="outline"
          size="sm"
          busy={checking}
          disabled={importing}
          icon={<UiIcon name="folder" className="icon--sm" />}
          onClick={() => fileRef.current?.click()}
        >
          {parsed ? t("library.import.another") : t("library.import.browse")}
        </Button>
      </div>

      {parsed && parsed.conflicts.length > 0 ? (
        <div className="import-conflicts">
          <p className="import-conflicts__lead">{t("library.import.conflictLead", { count: parsed.conflicts.length })}</p>
          <ul className="import-conflicts__list">
            {parsed.conflicts.map((conflict) => (
              <li key={conflict.source} className="import-conflict">
                <span className="import-conflict__source">{conflict.source}</span>
                <span className="import-conflict__targets">
                  {t("library.import.conflictTargets", { current: conflict.existingTarget || "—", imported: conflict.importedTarget || "—" })}
                </span>
                <button
                  type="button"
                  className="import-conflict__toggle"
                  aria-pressed={conflict.overwrite}
                  disabled={importing}
                  onClick={() => toggle(conflict.source)}
                >
                  {conflict.overwrite ? t("glossary.overwrite") : t("glossary.skip")}
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : parsed ? (
        <p className="import-conflicts__lead">{t("library.import.noConflicts")}</p>
      ) : null}

      <ul className="import-notes">
        <li>{t("library.import.noteCsv")}</li>
        <li>{t("library.import.noteConflicts")}</li>
      </ul>
    </Dialog>
  );
}
