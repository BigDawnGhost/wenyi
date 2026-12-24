import type { Term } from "../model/types";

// Match the byte limit on the shared glossary import route.
export const MAX_GLOSSARY_IMPORT_MIB = 5;
export const MAX_GLOSSARY_IMPORT_BYTES = MAX_GLOSSARY_IMPORT_MIB * 1024 * 1024;
/** `POST /glossary/terms/lookup` accepts at most this many sources per request. */
export const LOOKUP_BATCH = 500;

/** Return the complete request body, or null if its UTF-8 encoding exceeds the limit. */
export function glossaryImportBody(terms: Partial<Term>[]): string | null {
  const body = JSON.stringify({
    terms: terms.map(term => ({
      source: term.source || "",
      target: term.target || "",
      reading: term.reading || "",
      type: term.type || "term",
      gender: term.gender || "",
      aliases: term.aliases || [],
      note: term.note || "",
    })),
  });
  return new TextEncoder().encode(body).length <= MAX_GLOSSARY_IMPORT_BYTES ? body : null;
}

/** Why a chosen file cannot become an import; the dialog maps each reason to localized copy. */
export type GlossaryFileProblem = "unclosed-quote" | "invalid-json" | "not-a-list" | "empty";

export class GlossaryFileError extends Error {
  readonly problem: GlossaryFileProblem;
  constructor(problem: GlossaryFileProblem) {
    super(problem);
    this.name = "GlossaryFileError";
    this.problem = problem;
  }
}

/**
 * Parse the CSV export format back into terms.
 *
 * The reader is hand-written rather than split-based because a quoted cell may contain commas,
 * doubled quotes and newlines, and the header order is not fixed. An unterminated quote is a
 * hard error: silently returning partial rows would import a truncated glossary.
 */
export function parseGlossaryCsv(text: string): Partial<Term>[] {
  const rows: string[][] = [];
  let row: string[] = [];
  let value = "";
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const char = text[i];
    if (char === '"') {
      if (quoted && text[i + 1] === '"') {
        value += '"';
        i++;
      } else quoted = !quoted;
    } else if (!quoted && char === ",") {
      row.push(value);
      value = "";
    } else if (!quoted && char === "\n") {
      row.push(value.replace(/\r$/, ""));
      rows.push(row);
      row = [];
      value = "";
    } else value += char;
  }
  if (quoted) throw new GlossaryFileError("unclosed-quote");
  if (value || row.length) {
    row.push(value.replace(/\r$/, ""));
    rows.push(row);
  }
  const headers = (rows.shift() || []).map((header) => header.trim().replace(/^﻿/, ""));
  return rows
    .filter((values) => values.some(Boolean))
    .map((values) => {
      const cells: Record<string, string> = {};
      headers.forEach((header, index) => {
        cells[header] = values[index] ?? "";
      });
      return {
        source: cells.source ?? "",
        target: cells.target ?? "",
        reading: cells.reading ?? "",
        type: cells.type || "term",
        gender: cells.gender ?? "",
        note: cells.note ?? "",
        aliases: cells.aliases ? cells.aliases.split("|").filter(Boolean) : [],
      };
    });
}

/** Parse a chosen CSV or JSON file (by extension) into a non-empty list of terms. */
export function parseGlossaryFile(name: string, text: string): Partial<Term>[] {
  let items: unknown;
  if (name.toLowerCase().endsWith(".csv")) items = parseGlossaryCsv(text);
  else {
    try {
      items = JSON.parse(text);
    } catch {
      throw new GlossaryFileError("invalid-json");
    }
  }
  if (
    !Array.isArray(items) ||
    items.some((item) => !item || typeof item.source !== "string" || typeof item.target !== "string")
  ) {
    throw new GlossaryFileError("not-a-list");
  }
  if (items.length === 0) throw new GlossaryFileError("empty");
  return items as Partial<Term>[];
}

/** An imported source that already exists; `overwrite` false keeps the saved term. */
export type ImportConflict = { source: string; existingTarget: string; importedTarget: string; overwrite: boolean };

/** Imported entries whose source is already in the glossary, in file order, once per source. */
export function importConflicts(items: Partial<Term>[], existing: Pick<Term, "source" | "target">[]): ImportConflict[] {
  const saved = new Map(existing.map((term) => [term.source, term.target]));
  const seen = new Set<string>();
  const conflicts: ImportConflict[] = [];
  for (const item of items) {
    const source = item.source ?? "";
    if (!saved.has(source) || seen.has(source)) continue;
    seen.add(source);
    conflicts.push({ source, existingTarget: saved.get(source) ?? "", importedTarget: item.target ?? "", overwrite: true });
  }
  return conflicts;
}

/** Entries to send after the user skipped some conflicts. */
export function selectImported(items: Partial<Term>[], conflicts: ImportConflict[]): Partial<Term>[] {
  const skipped = new Set(conflicts.filter((conflict) => !conflict.overwrite).map((conflict) => conflict.source));
  return items.filter((item) => !skipped.has(item.source ?? ""));
}

/** Distinct sources split into lookup-sized batches. */
export function lookupBatches(items: Partial<Term>[]): string[][] {
  const sources = [...new Set(items.map((item) => item.source ?? "").filter(Boolean))];
  const batches: string[][] = [];
  for (let offset = 0; offset < sources.length; offset += LOOKUP_BATCH) {
    batches.push(sources.slice(offset, offset + LOOKUP_BATCH));
  }
  return batches;
}
