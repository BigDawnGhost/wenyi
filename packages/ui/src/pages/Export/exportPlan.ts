/** Pure export-form rules, mirroring the backend writers so the form only offers what applies. */
import type { ExportFormat, ExportOptions, ExportRecord, ProjectDetail } from "../../model/types";

/** Format names are the same in every interface language. */
export const FORMAT_LABEL: Record<string, string> = {
  epub: "EPUB",
  txt: "TXT",
  html: "HTML",
  markdown: "Markdown",
  docx: "DOCX",
  pdf: "PDF",
};
export const formatLabel = (format: string) => FORMAT_LABEL[format] ?? format.toUpperCase();

export type BilingualOrder = NonNullable<ExportOptions["order"]>;

/** The `output.*` choices a new export starts from. */
export type OutputChoices = {
  bilingual: boolean;
  order: BilingualOrder;
  aboutPage: boolean;
  preserveSourceStyle: boolean;
};

/** Read `output.*` from an effective configuration, with the configuration model's defaults. */
export function outputDefaults(effective: Record<string, unknown> | undefined): OutputChoices {
  const raw = effective?.output;
  const output = raw && typeof raw === "object" ? (raw as Record<string, unknown>) : {};
  return {
    bilingual: output.bilingual === true,
    order: output.bilingual_order === "source_first" ? "source_first" : "target_first",
    aboutPage: output.about_page !== false,
    preserveSourceStyle: output.bilingual_preserve_source_style === true,
  };
}

/** The format the backend picks for "automatic": the source's own HTML/DOCX, PDF for BabelDOC books, else EPUB. */
export function automaticFormat(project: Pick<ProjectDetail, "fmt" | "output_formats">): string {
  if (project.fmt === "html" || project.fmt === "docx") return project.fmt;
  return project.output_formats.includes("pdf") ? "pdf" : "epub";
}

/** Which per-export options the chosen writer honours. */
export function applicableOptions(format: string, bilingual: boolean) {
  return {
    order: bilingual,
    aboutPage: format === "epub",
    preserveSourceStyle: bilingual && ["epub", "html", "docx"].includes(format),
  };
}

/** Request body for `POST /exports`; options a writer ignores are sent as their neutral value. */
export function exportRequest(format: ExportFormat | "", resolved: string, choices: OutputChoices): ExportOptions {
  const applies = applicableOptions(resolved, choices.bilingual);
  return {
    format: format || undefined,
    bilingual: choices.bilingual,
    order: choices.order,
    about_page: choices.aboutPage,
    preserve_source_style: applies.preserveSourceStyle && choices.preserveSourceStyle,
  };
}

const IN_FLIGHT = new Set(["pending", "queued", "running"]);
export const isExportInFlight = (record: Pick<ExportRecord, "status">) => IN_FLIGHT.has(record.status);

/** Last path segment of a stored export path (either separator). */
export function exportFileName(path: string | null | undefined): string {
  if (!path) return "";
  return path.split(/[\\/]/).pop() ?? path;
}
