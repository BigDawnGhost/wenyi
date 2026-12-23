/**
 * Unsaved edits of the global settings form, kept as field changes rather than a copy of the
 * whole document. The page shows `applyDraft(saved, draft)`; after a reload (for example a
 * revision conflict) the same edits are laid over the newest saved document, so nothing the
 * person typed is lost and nothing they did not touch is overwritten.
 */
export type Document = Record<string, unknown>;
export type Path = readonly string[];
export type Draft = ReadonlyMap<string, { path: Path; value: unknown }>;

export const EMPTY_DRAFT: Draft = new Map();

const isDocument = (value: unknown): value is Document =>
  !!value && typeof value === "object" && !Array.isArray(value);

export function getIn(document: unknown, path: Path): unknown {
  let current = document;
  for (const key of path) {
    if (!isDocument(current) || !Object.hasOwn(current, key)) return undefined;
    current = current[key];
  }
  return current;
}

/** Copy of `document` with `value` at `path`; `undefined` removes the field. */
export function setIn(document: Document, path: Path, value: unknown): Document {
  if (path.length === 0) return isDocument(value) ? value : document;
  const [key, ...rest] = path;
  const next = { ...document };
  if (rest.length === 0) {
    if (value === undefined) delete next[key];
    else next[key] = value;
    return next;
  }
  next[key] = setIn(isDocument(document[key]) ? document[key] : {}, rest, value);
  return next;
}

/** Structural equality for JSON values; key order does not matter. */
export function sameValue(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (Array.isArray(a) || Array.isArray(b)) {
    return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((item, index) => sameValue(item, b[index]));
  }
  if (!isDocument(a) || !isDocument(b)) return false;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every((key) => Object.hasOwn(b, key) && sameValue(a[key], b[key]));
}

export const isWithin = (path: Path, ancestor: Path) =>
  ancestor.length <= path.length && ancestor.every((key, index) => path[index] === key);

/**
 * Record one field change. It replaces earlier changes inside the same field, and a value equal
 * to what the document would show without it drops the entry again, so reverting a control
 * leaves the form clean.
 */
export function withChange(draft: Draft, saved: Document, path: Path, value: unknown): Draft {
  const next = new Map([...draft].filter(([, entry]) => !isWithin(entry.path, path)));
  if (!sameValue(getIn(applyDraft(saved, next), path), value)) next.set(JSON.stringify(path), { path, value });
  return next;
}

/**
 * The document the form shows and saves. Any model edit clears `llm.preset`, because a preset
 * re-expands its defaults on load and would override the routes chosen here.
 */
export function applyDraft(saved: Document, draft: Draft): Document {
  let document = saved;
  let touchesModels = false;
  for (const { path, value } of draft.values()) {
    document = setIn(document, path, value);
    if (path[0] === "llm") touchesModels = true;
  }
  return touchesModels ? setIn(document, ["llm", "preset"], null) : document;
}

/** True when the draft changes `prefix` or anything inside it (or a field that contains it). */
export function touches(draft: Draft, prefix: Path): boolean {
  return [...draft.values()].some(({ path }) => isWithin(path, prefix) || isWithin(prefix, path));
}
