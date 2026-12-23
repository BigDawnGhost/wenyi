import { useEffect, useId, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../../api";
import { useI18n } from "../../i18n";
import { languageName } from "../../i18n/labels";
import { formatBytes } from "../../model/format";
import type { Capabilities, ProjectDetail, ProjectInput, StrategyTemplate } from "../../model/types";
import { platform, releaseSource, type ProjectSource } from "../../platform";
import { useAsync } from "../../hooks/useAsync";
import { Button } from "../Button/Button";
import { Dialog } from "../Dialog/Dialog";
import { Input } from "../Field/Field";
import { ErrorNotice } from "../Notice/Notice";
import { Select } from "../Select/Select";
import { toast } from "../Toast/Toast";
import { UiIcon } from "../UiIcon/UiIcon";
import { extensionOf, sourceExtensions, sourceRefusal, suggestedName } from "./sourceFormats";
import "./CreateProjectPanel.css";

type Genre = NonNullable<ProjectInput["prompt_genre"]>;
type PdfBackend = "" | NonNullable<ProjectInput["pdf_backend"]>;

/**
 * Create-project dialog opened from the sidebar's dashed row, following the wenyi-renais form:
 * name, source → target language, translation style, the source file (picker or drop zone),
 * the project folder (hosts with a native picker), and the creation-time workflow options.
 * Hosts with a project library can also adopt an existing project folder. A failed upload keeps
 * the form for a retry; a single-use native source has to be chosen again.
 */
export function CreateProjectPanel({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  /** A project now exists (created or imported); the caller selects it and closes the dialog. */
  onCreated: (project: ProjectDetail) => void;
}) {
  const { t, locale } = useI18n();
  const client = useQueryClient();
  const library = platform().capabilities.library;
  const caps = useAsync<Capabilities>(["capabilities"], () => api.capabilities());
  const templates = useAsync<StrategyTemplate[]>(["templates"], () => api.listTemplates());
  const formId = useId();
  const nameRef = useRef<HTMLInputElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const zoneRef = useRef<HTMLDivElement>(null);

  const [name, setName] = useState("");
  const [source, setSource] = useState("auto");
  const [target, setTarget] = useState("zh");
  const [genre, setGenre] = useState<Genre>("literary");
  const [template, setTemplate] = useState("");
  const [precisionMode, setPrecisionMode] = useState(false);
  const [glossaryNotes, setGlossaryNotes] = useState(false);
  const [prepareSource, setPrepareSource] = useState(false);
  const [pdfBackend, setPdfBackend] = useState<PdfBackend>("");
  const [sourceFile, setSourceFile] = useState<ProjectSource | null>(null);
  const [selectionError, setSelectionError] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [sourceConsumed, setSourceConsumed] = useState(false);
  // Null keeps the installation's default library folder.
  const [folder, setFolder] = useState<string | null>(null);
  const [choosingFolder, setChoosingFolder] = useState(false);
  const [folderFailure, setFolderFailure] = useState<unknown>(null);
  const [creating, setCreating] = useState(false);
  const [createFailure, setCreateFailure] = useState<unknown>(null);
  const [importing, setImporting] = useState(false);
  const [importFailure, setImportFailure] = useState<unknown>(null);

  const mounted = useRef(true);
  const uploading = useRef<ProjectSource | null>(null);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  // A replaced or abandoned native source releases its lease; an in-flight upload keeps it.
  useEffect(
    () => () => {
      if (uploading.current !== sourceFile) releaseSource(sourceFile);
    },
    [sourceFile],
  );

  const languages = useMemo(() => (caps.data?.languages ?? []).filter((language) => language.code !== "auto"), [caps.data]);
  const languageLabel = (code: string, fallback: string) => `${languageName(code, fallback, locale)} (${code})`;
  const sourceOptions = [
    { value: "auto", label: t("progress.detectAutomatically") },
    ...languages.map((language) => ({ value: language.code, label: languageLabel(language.code, language.name) })),
  ];
  const targetOptions = languages.map((language) => ({ value: language.code, label: languageLabel(language.code, language.name) }));
  const formats = caps.data?.input_formats ?? [];
  const extensions = caps.data ? sourceExtensions(formats) : null;
  const pdfBackends = caps.data?.pdf.backends ?? [];
  const templateList = templates.data ?? [];

  // The default target must be one the server offers.
  useEffect(() => {
    if (languages.length && !languages.some((language) => language.code === target)) setTarget(languages[0].code);
  }, [languages, target]);

  const locked = creating || importing;
  const sameLanguage = source !== "auto" && source === target;
  const refusal = sourceFile ? sourceRefusal(sourceFile, extensions) : null;
  const fileProblem = refusal === "empty" ? t("createProject.emptyFile") : refusal === "unsupported" ? t("createProject.unsupportedFile") : null;
  const isPdf = sourceFile ? extensionOf(sourceFile.name) === "pdf" : false;
  const canCreate = Boolean(name.trim() && sourceFile && !sourceConsumed && !fileProblem && !sameLanguage && caps.data && !locked);

  const selectSource = (file: ProjectSource) => {
    if (locked) return false;
    const problem = sourceRefusal(file, extensions);
    if (problem) {
      setSelectionError(t(problem === "empty" ? "createProject.emptyFile" : "createProject.unsupportedFile"));
      return false;
    }
    setSelectionError(null);
    setSourceFile(file);
    setSourceConsumed(false);
    setCreateFailure(null);
    setName((current) => (current.trim() ? current : suggestedName(file.name)));
    return true;
  };

  // The host owns drag-and-drop: a browser File or a native, single-use source capability.
  const selection = useRef({ locked, selectSource });
  selection.current = { locked, selectSource };
  useEffect(() => {
    const zone = zoneRef.current;
    if (!open || !zone) return;
    return platform().bindSourceDrop(zone, {
      get disabled() {
        return selection.current.locked;
      },
      select: (file) => selection.current.selectSource(file),
      dragging: setDragOver,
      error: setSelectionError,
    });
  }, [open]);
  useEffect(() => {
    if (locked) setDragOver(false);
  }, [locked]);

  const clearSource = () => {
    setSourceFile(null);
    setSourceConsumed(false);
    setSelectionError(null);
    if (fileRef.current) fileRef.current.value = "";
  };

  const chooseFolder = async () => {
    if (!library || choosingFolder) return;
    setChoosingFolder(true);
    setFolderFailure(null);
    try {
      const chosen = await library.choose();
      if (!chosen) return;
      // Ask before creating, so a refusal is explained while the choice is still on screen.
      setFolder(library.admitLocation ? await library.admitLocation(chosen) : chosen);
    } catch (error) {
      setFolderFailure(error);
    } finally {
      setChoosingFolder(false);
    }
  };

  const create = async () => {
    const file = sourceFile;
    if (!canCreate || !file) return;
    setCreating(true);
    setCreateFailure(null);
    uploading.current = file;
    try {
      const strategy = template ? { template } : undefined;
      const created = await api.createProject(
        {
          name: name.trim(),
          source_lang: source,
          target_lang: target,
          prepare: prepareSource,
          translation_mode: precisionMode ? "three_draft_synthesis" : "standard",
          glossary_notes: glossaryNotes,
          prompt_genre: genre,
          pdf_backend: isPdf && pdfBackend ? pdfBackend : null,
          // Omitted rather than null when no folder was chosen: the server default applies.
          ...(folder ? { location: folder } : {}),
          ...(strategy ? { strategy } : {}),
        },
        file,
      );
      client.setQueryData(["project", created.id], created);
      void client.invalidateQueries({ queryKey: ["projects"] });
      onCreated(created);
    } catch (error) {
      setCreateFailure(error);
      // A native source grant is single-use, even when the upload failed.
      if ("upload" in file) setSourceConsumed(true);
    } finally {
      uploading.current = null;
      if (!mounted.current) releaseSource(file);
      setCreating(false);
    }
  };

  const importExisting = async () => {
    if (!library || locked) return;
    setImporting(true);
    setImportFailure(null);
    try {
      const chosen = await library.choose();
      if (!chosen) return;
      const imported = await library.importProject(chosen);
      client.setQueryData(["project", imported.id], imported);
      void client.invalidateQueries({ queryKey: ["projects"] });
      toast.success(t("dashboard.projectImported", { name: imported.name }));
      if (imported.source_changed) toast.warning(t("dashboard.sourceChangedAfterImport"));
      onCreated(imported);
    } catch (error) {
      setImportFailure(error);
    } finally {
      setImporting(false);
    }
  };

  return (
    <Dialog
      open={open}
      title={t("common.createProject")}
      onClose={onClose}
      width={760}
      initialFocus={nameRef}
      returnFocus={() => document.getElementById("create-project-trigger")}
      footer={
        <>
          {sourceConsumed ? <p className="create-footnote" role="status">{t("createProject.selectSourceAgain")}</p> : null}
          {library ? (
            <Button
              variant="outline"
              size="sm"
              busy={importing}
              disabled={creating}
              icon={<UiIcon name="folder" className="icon--sm" />}
              onClick={() => void importExisting()}
            >
              {t("dashboard.importProject")}
            </Button>
          ) : null}
          <Button
            type="submit"
            form={formId}
            variant="primary"
            size="sm"
            busy={creating}
            disabled={!canCreate && !creating}
            icon={<UiIcon name="plus" className="icon--sm" />}
          >
            {creating ? t("createProject.uploading") : t("common.createProject")}
          </Button>
        </>
      }
    >
      <form
        id={formId}
        className="create-form"
        onSubmit={(event) => {
          event.preventDefault();
          void create();
        }}
      >
        <ErrorNotice error={caps.error} onRetry={caps.reload} />
        {importFailure ? (
          <div className="create-import-failure">
            <p className="create-import-failure__title">{t("dashboard.couldNotImportProject")}</p>
            <ErrorNotice error={importFailure} />
          </div>
        ) : null}
        <ErrorNotice error={createFailure} />

        <section className="card ov-usage create-card">
          <div className="ov-usage__head">
            <h3 className="card__title">{t("shell.create.basics")}</h3>
            <span className="card__meta">{t("shell.create.basicsMeta")}</span>
          </div>
          <div className="ov-usage__body">
            <div className="create-field">
              <label className="create-label" htmlFor={`${formId}-name`}>{t("createProject.projectName")}</label>
              <Input
                ref={nameRef}
                id={`${formId}-name`}
                value={name}
                placeholder={t("shell.create.namePlaceholder")}
                disabled={locked}
                onChange={(event) => setName(event.target.value)}
              />
            </div>
            <div className="create-lang-grid">
              <div className="create-field">
                <span className="create-label" aria-hidden="true">{t("createProject.sourceLanguage")}</span>
                <Select label={t("createProject.sourceLanguage")} value={source} onValueChange={setSource} options={sourceOptions} disabled={locked} />
              </div>
              <span className="create-lang-arrow" aria-hidden="true"><UiIcon name="chevron-right" className="icon--sm" /></span>
              <div className="create-field">
                <span className="create-label" aria-hidden="true">{t("createProject.targetLanguage")}</span>
                <Select
                  label={t("createProject.targetLanguage")}
                  value={target}
                  onValueChange={setTarget}
                  options={targetOptions}
                  disabled={locked || !caps.data}
                />
              </div>
              <div className="create-field">
                <span className="create-label" aria-hidden="true">{t("createProject.promptGenre")}</span>
                <Select
                  label={t("createProject.promptGenre")}
                  value={genre}
                  onValueChange={(value) => setGenre(value === "academic" ? "academic" : "literary")}
                  disabled={locked}
                  options={[
                    { value: "literary", label: t("createProject.literaryGenre") },
                    { value: "academic", label: t("createProject.academicGenre") },
                  ]}
                />
              </div>
            </div>
            {sameLanguage ? <p className="create-warning" role="alert">{t("shell.create.sameLanguage")}</p> : null}
          </div>
        </section>

        <section className="card ov-usage create-card">
          <div className="ov-usage__head">
            <h3 className="card__title">{t("shell.create.source")}</h3>
            <span className="card__meta">{t("shell.create.sourceMeta")}</span>
          </div>
          <div className="ov-usage__body">
            <input
              ref={fileRef}
              type="file"
              className="create-file-input"
              aria-label={t("createProject.uploadSource")}
              accept={(extensions ?? []).map((extension) => `.${extension}`).join(",")}
              disabled={locked}
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) selectSource(file);
                event.currentTarget.value = "";
              }}
            />
            <div
              ref={zoneRef}
              className="create-source"
              role="group"
              aria-label={t("createProject.sourceDropZone")}
              aria-disabled={locked || undefined}
              data-dragover={dragOver ? "true" : undefined}
            >
              <span className="create-source__icon" aria-hidden="true"><UiIcon name="upload" /></span>
              <span className="create-source__text" aria-live="polite">
                <span className="create-source__hint">{dragOver ? t("createProject.releaseFile") : t("shell.create.dropHint")}</span>
                {formats.length > 0 ? <span className="create-source__formats">{formats.join(" · ").toUpperCase()}</span> : null}
              </span>
              <Button
                variant="outline"
                size="sm"
                disabled={locked}
                icon={<UiIcon name="folder" className="icon--sm" />}
                onClick={() => fileRef.current?.click()}
              >
                {t("createProject.browseFiles")}
              </Button>
            </div>
            {selectionError ? <p className="create-warning" role="alert">{selectionError}</p> : null}
            {sourceFile ? (
              <div className="create-file-row" data-invalid={fileProblem ? "true" : undefined}>
                <UiIcon name="file" className="icon--sm" />
                <span className="create-file__name" title={sourceFile.name}>{sourceFile.name}</span>
                <span className="create-file__size text-tabular">{formatBytes(sourceFile.size)}</span>
                <button
                  type="button"
                  className="icon-button"
                  aria-label={t("shell.create.removeFile")}
                  title={t("shell.create.removeFile")}
                  disabled={locked}
                  onClick={clearSource}
                >
                  <UiIcon name="x" className="icon--sm" />
                </button>
              </div>
            ) : null}
            {fileProblem ? <p className="create-warning" role="alert">{fileProblem}</p> : null}
            {isPdf && pdfBackends.length > 0 ? (
              <div className="create-field create-pdf">
                <span className="create-label" aria-hidden="true">{t("settings.pdfParser")}</span>
                <Select
                  label={t("settings.pdfParser")}
                  value={pdfBackend}
                  onValueChange={(value) => setPdfBackend(value as PdfBackend)}
                  disabled={locked}
                  options={[
                    { value: "", label: t("createProject.serverDefault") },
                    ...pdfBackends.map((backend) => ({ value: backend, label: backend === "mineru" ? "MinerU" : backend === "babeldoc" ? "BabelDOC" : backend })),
                  ]}
                />
              </div>
            ) : null}
          </div>
        </section>

        {library ? (
          <section className="card ov-usage create-card">
            <div className="ov-usage__head">
              <h3 className="card__title">{t("createProject.location")}</h3>
              <span className="card__meta">{folder ? t("shell.create.folderChosen") : t("shell.create.folderMeta")}</span>
            </div>
            <div className="ov-usage__body">
              <div className="create-location">
                <Input
                  aria-label={t("createProject.location")}
                  readOnly
                  value={folder ?? ""}
                  placeholder={t("createProject.locationDefault")}
                  disabled={locked}
                  title={folder ?? undefined}
                />
                <Button
                  variant="outline"
                  size="sm"
                  busy={choosingFolder}
                  disabled={locked}
                  icon={<UiIcon name="folder" className="icon--sm" />}
                  onClick={() => void chooseFolder()}
                >
                  {t("createProject.chooseLocation")}
                </Button>
                {folder ? (
                  <Button variant="ghost" size="sm" disabled={locked} onClick={() => setFolder(null)}>
                    {t("createProject.locationUseDefault")}
                  </Button>
                ) : null}
              </div>
              <ErrorNotice error={folderFailure} />
            </div>
          </section>
        ) : null}

        <section className="card ov-usage create-card">
          <div className="ov-usage__head">
            <h3 className="card__title">{t("shell.create.workflow")}</h3>
            <span className="card__meta">{t("shell.create.workflowMeta")}</span>
          </div>
          <div className="ov-usage__body">
            {templateList.length > 1 ? (
              <div className="create-field">
                <span className="create-label" aria-hidden="true">{t("shell.create.template")}</span>
                <Select
                  label={t("shell.create.template")}
                  value={template}
                  onValueChange={setTemplate}
                  disabled={locked}
                  options={[
                    { value: "", label: t("createProject.serverDefault") },
                    ...templateList.map((item) => ({ value: item.name, label: item.description ? `${item.name} · ${item.description}` : item.name })),
                  ]}
                />
              </div>
            ) : null}
            <div className="create-toggles">
              <label className="checkbox-label">
                <input type="checkbox" className="checkbox" checked={precisionMode} disabled={locked} onChange={(event) => setPrecisionMode(event.target.checked)} />
                {t("createProject.precisionMode")}
              </label>
              <label className="checkbox-label" title={t("createProject.glossaryNotesHint")}>
                <input type="checkbox" className="checkbox" checked={glossaryNotes} disabled={locked} onChange={(event) => setGlossaryNotes(event.target.checked)} />
                {t("createProject.glossaryNotes")}
              </label>
              <label className="checkbox-label">
                <input type="checkbox" className="checkbox" checked={prepareSource} disabled={locked} onChange={(event) => setPrepareSource(event.target.checked)} />
                {t("createProject.prepareSource")}
              </label>
            </div>
            {glossaryNotes ? <p className="create-hint">{t("createProject.glossaryNotesHint")}</p> : null}
          </div>
        </section>
      </form>
    </Dialog>
  );
}
