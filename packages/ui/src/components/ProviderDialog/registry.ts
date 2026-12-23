/** Pure edits of the global `llm` registry: connections and the models registered under them. */
export type Document = Record<string, unknown>;
export type Renames = Record<string, string>;

/** Read an optional mapping from a loosely typed configuration document. */
export const object = (value: unknown): Document =>
  value && typeof value === "object" && !Array.isArray(value) ? (value as Document) : {};

/** Connection IDs accepted by the backend registry. */
export const CONNECTION_ID_PATTERN = /^[a-zA-Z][a-zA-Z0-9_-]*$/;
export const CONNECTION_ID_MAX_LENGTH = 200;

export function isConnectionId(value: string) {
  return value.length <= CONNECTION_ID_MAX_LENGTH && CONNECTION_ID_PATTERN.test(value);
}

// Connection IDs cannot contain "/", but remote model names (e.g. "org/model") can.
export function splitModelRef(ref: string) {
  const slash = ref.indexOf("/");
  return { provider: ref.slice(0, slash), model: ref.slice(slash + 1) };
}

/** "connection / model", the way a model reference is shown to people. */
export function modelRefLabel(ref: string) {
  const { provider, model } = splitModelRef(ref);
  return provider ? `${provider} / ${model}` : model;
}

export function nextId(prefix: string, ids: string[]) {
  let index = 1;
  while (ids.includes(`${prefix}${index}`)) index++;
  return `${prefix}${index}`;
}

/** Stage routes after renaming model references; untouched routes are copied unchanged. */
export function renameSelections(llm: Document, renames: Renames): Document {
  const renamed = (ref: unknown) =>
    typeof ref === "string" && Object.hasOwn(renames, ref) ? renames[ref] : ref;
  return {
    routes: Object.fromEntries(
      Object.entries(object(llm.routes)).map(([id, raw]) => {
        const route = object(raw);
        return [
          id,
          {
            ...route,
            model: renamed(route.model),
            ...(Array.isArray(route.fallbacks) ? { fallbacks: route.fallbacks.map(renamed) } : {}),
          },
        ];
      }),
    ),
  };
}

/** True when a stage route selects the model as primary or fallback; such a model cannot be removed. */
export function isModelReferenced(llm: Document, ref: string): boolean {
  return Object.values(object(llm.routes)).some((raw) => {
    const route = object(raw);
    return route.model === ref || (Array.isArray(route.fallbacks) && route.fallbacks.includes(ref));
  });
}

/** Model names registered under one connection, in registry order. */
export function connectionModels(llm: Document, connection: string): string[] {
  return Object.keys(object(llm.models))
    .map(splitModelRef)
    .filter((ref) => ref.provider === connection)
    .map((ref) => ref.model);
}
