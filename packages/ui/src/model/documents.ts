/** Pure edits over JSON documents (the global and project configuration). */
export type JsonDocument = Record<string, unknown>;
export type Path = readonly string[];

const isDocument = (value: unknown): value is JsonDocument =>
  !!value && typeof value === "object" && !Array.isArray(value);

/** Copy of `document` with `value` at `path`; `undefined` removes the field. */
export function setIn(document: JsonDocument, path: Path, value: unknown): JsonDocument {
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

/**
 * Lay the changes from `base` to `draft` over `latest`, field by field. Undefined when both
 * sides changed one field to different values: neither may silently win.
 */
export function mergeDocument(base: JsonDocument, draft: JsonDocument, latest: JsonDocument): JsonDocument | undefined {
  const next = { ...latest };
  for (const key of new Set([...Object.keys(base), ...Object.keys(draft)])) {
    const [from, mine, theirs] = [base[key], draft[key], latest[key]];
    if (sameValue(from, mine) || sameValue(mine, theirs)) continue;
    if (isDocument(from) && isDocument(mine) && isDocument(theirs)) {
      const merged = mergeDocument(from, mine, theirs);
      if (!merged) return undefined;
      next[key] = merged;
    } else if (!sameValue(from, theirs)) return undefined;
    else if (Object.hasOwn(draft, key)) next[key] = mine;
    else delete next[key];
  }
  return next;
}
