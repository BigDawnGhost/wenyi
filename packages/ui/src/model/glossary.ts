/**
 * Glossary vocabulary and pure helpers for the library terms tab. The backend keeps `type` as an
 * arbitrary string, so known types get interface labels and any other value shows as written.
 */
import type { MessageKey } from "../i18n/catalog";
import type { Term } from "./types";

type Translate = (key: MessageKey, values?: Record<string, unknown>) => string;

/** Types the extraction schema emits, in the order the filter and the term form list them. */
const TERM_TYPE_LABELS: Record<string, MessageKey> = {
  term: "common.terms",
  person: "glossary.person",
  place: "glossary.place",
  organization: "glossary.organization",
  technique: "glossary.technique",
  item: "glossary.item",
  setting: "glossary.setting",
  appellation: "glossary.appellation",
  honorific: "glossary.honorific",
  speech: "glossary.speechHabit",
  fixed_expression: "glossary.fixedExpression",
};

export const KNOWN_TERM_TYPES = Object.keys(TERM_TYPE_LABELS);

export function termTypeLabel(type: string, t: Translate): string {
  return Object.hasOwn(TERM_TYPE_LABELS, type) ? t(TERM_TYPE_LABELS[type]) : type;
}

/** Known types first, then custom ones (sorted), without duplicates or empty values. */
export function termTypeChoices(extra: Iterable<string>): string[] {
  const custom = [...new Set(extra)].filter((type) => type && !KNOWN_TERM_TYPES.includes(type)).sort();
  return [...KNOWN_TERM_TYPES, ...custom];
}

const TERM_STATUS_LABELS: Record<string, MessageKey> = {
  ok: "library.status.ok",
  conflict: "library.status.conflict",
};

export function termStatusLabel(status: string, t: Translate): string {
  return Object.hasOwn(TERM_STATUS_LABELS, status) ? t(TERM_STATUS_LABELS[status]) : status || "—";
}

/** Rows shown before the list area has been measured. */
export const PAGE_SIZE = 12;
/** The paged terms endpoint refuses larger pages. */
export const MAX_PAGE_SIZE = 200;

/** Whole rows that fit in the measured list area, between one and the endpoint's maximum. */
export function rowsPerPage(areaHeight: number, headHeight: number, rowHeight: number): number {
  if (!(rowHeight > 0)) return PAGE_SIZE;
  const rows = Math.floor((areaHeight - headHeight - 2) / rowHeight);
  return Math.max(1, Math.min(MAX_PAGE_SIZE, Number.isFinite(rows) ? rows : 1));
}

/** Last valid page index for `total` rows; 0 for an empty list. */
export function lastPage(total: number, perPage: number): number {
  return Math.max(0, Math.ceil(total / Math.max(1, perPage)) - 1);
}

/**
 * Term notes are newline-separated lines; extraction writes facts as `[fact] {"text": "..."}`.
 * Extract the readable texts so the table shows clean text instead of raw JSON; any line that is
 * not that shape is kept verbatim.
 */
export function parseTermNotes(note: string): string[] {
  if (!note) return [];
  return note
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const match = line.match(/^\[[^\]]+\]\s*(\{[\s\S]*\})$/);
      if (match) {
        try {
          const payload = JSON.parse(match[1]) as { text?: unknown };
          if (typeof payload.text === "string" && payload.text.trim()) return payload.text.trim();
        } catch {
          /* fall through to the raw line */
        }
      }
      return line;
    });
}

/** Split the alias field on 、 , ， ; ； or newlines, trimming and dropping duplicates. */
export function parseAliases(text: string): string[] {
  const aliases = text
    .split(/[、,，;；\n]/)
    .map((alias) => alias.trim())
    .filter(Boolean);
  return [...new Set(aliases)];
}

export function emptyTerm(): Term {
  return { source: "", target: "", reading: "", type: "term", gender: "", aliases: [], first_chapter: null, note: "", status: "ok" };
}

/** The editable fields the term form submits (`TermIn`). */
export type TermDraft = Pick<Term, "source" | "target" | "reading" | "type" | "gender" | "note"> & { aliases: string };

export function termDraft(term: Term): TermDraft {
  return {
    source: term.source,
    target: term.target,
    reading: term.reading,
    type: term.type || "term",
    gender: term.gender,
    note: term.note,
    aliases: term.aliases.join("、"),
  };
}

/** Request body for add/update; the backend refuses blank sources and targets. */
export function termBody(draft: TermDraft) {
  return {
    source: draft.source.trim(),
    target: draft.target.trim(),
    reading: draft.reading.trim(),
    type: draft.type.trim() || "term",
    gender: draft.gender,
    aliases: parseAliases(draft.aliases),
    note: draft.note,
  };
}

export function draftIsComplete(draft: TermDraft): boolean {
  return Boolean(draft.source.trim() && draft.target.trim());
}
