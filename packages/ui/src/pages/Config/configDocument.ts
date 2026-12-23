/**
 * Pure edits and derivations over the project configuration document (`ProjectConfig.effective`).
 * The page edits a copy of that document and saves it back as YAML (JSON is valid YAML), so every
 * edit keeps the fields it does not touch, including creation-time choices.
 */
import type { ModelCheckResult, ModelRoute, RegisteredModel } from "../../model/types";

export type ConfigDocument = Record<string, unknown>;

export function asRecord(value: unknown): ConfigDocument {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? (value as ConfigDocument) : {};
}

export const section = (document: ConfigDocument, key: string) => asRecord(document[key]);

/** Change one field of one section and keep everything else. */
export function withField(document: ConfigDocument, group: string, key: string, value: unknown): ConfigDocument {
  return { ...document, [group]: { ...section(document, group), [key]: value } };
}

/** The model reference an operation routes to in the document, or "" when it names none. */
export function routeModel(document: ConfigDocument, operation: string): string {
  const model = asRecord(section(section(document, "llm"), "routes")[operation]).model;
  return typeof model === "string" ? model : "";
}

/**
 * Route one operation to another registered model. A promoted fallback leaves the fallback list,
 * and a thinking level the new model does not offer is cleared explicitly: omitting it would let
 * the global route's level come back when the project document is saved.
 */
export function withRouteModel(
  document: ConfigDocument,
  operation: string,
  model: string,
  registered: Record<string, RegisteredModel>,
): ConfigDocument {
  const llm = section(document, "llm");
  const routes = section(llm, "routes");
  const route: ConfigDocument = { ...asRecord(routes[operation]), model };
  if (Array.isArray(route.fallbacks)) route.fallbacks = route.fallbacks.filter((id) => id !== model);
  const levels = registered[model]?.thinking_levels ?? [];
  if (typeof route.thinking === "string" && !levels.includes(route.thinking)) route.thinking = null;
  return { ...document, llm: { ...llm, routes: { ...routes, [operation]: route } } };
}

const THINKING_ORDER = ["off", "minimal", "low", "medium", "high", "xhigh", "max"];

/** Thinking levels a registered model accepts, weakest first; unknown levels keep their order at the end. */
export function thinkingLevels(registered: Record<string, RegisteredModel>, model: string): string[] {
  const levels = registered[model]?.thinking_levels ?? [];
  return [
    ...THINKING_ORDER.filter((level) => levels.includes(level)),
    ...levels.filter((level) => !THINKING_ORDER.includes(level)),
  ];
}

/** The thinking level an operation runs with: its route's own, else the model's registered value. */
export function routeThinking(
  document: ConfigDocument,
  operation: string,
  registered: Record<string, RegisteredModel>,
): string {
  const thinking = asRecord(section(section(document, "llm"), "routes")[operation]).thinking;
  if (typeof thinking === "string") return thinking;
  return registered[routeModel(document, operation)]?.thinking_value ?? "";
}

export function withRouteThinking(document: ConfigDocument, operation: string, level: string): ConfigDocument {
  const llm = section(document, "llm");
  const routes = section(llm, "routes");
  return { ...document, llm: { ...llm, routes: { ...routes, [operation]: { ...asRecord(routes[operation]), thinking: level } } } };
}

/** Pipeline switches the workflow card offers, in display order. */
export const WORKFLOW_FLAGS = ["book_understanding", "polish", "review", "review_autofix"] as const;
export type WorkflowFlag = (typeof WORKFLOW_FLAGS)[number];

export const isPrecisionMode = (document: ConfigDocument) =>
  section(document, "pipeline").translation_mode === "three_draft_synthesis";

export type BilingualOrder = "target_first" | "source_first";

/** Export preferences with the backend defaults applied (about page on, source styling off). */
export function outputPreferences(document: ConfigDocument) {
  const output = section(document, "output");
  return {
    bilingualOrder: (output.bilingual_order === "source_first" ? "source_first" : "target_first") as BilingualOrder,
    aboutPage: output.about_page !== false,
    preserveSourceStyle: Boolean(output.bilingual_preserve_source_style),
  };
}

/**
 * What a save sends: the YAML draft verbatim, else the edited document as JSON, else nothing.
 * The two drafts never coexist; each locks the other's controls.
 */
export function saveBody(draft: ConfigDocument | undefined, yamlText: string | undefined): string | undefined {
  if (yamlText !== undefined) return yamlText;
  if (draft !== undefined) return JSON.stringify(draft, null, 2);
  return undefined;
}

/** Resolved routes grouped by model profile, in first-seen order. */
export type RouteProfile = {
  profile: string;
  model: string;
  provider: string;
  providerKind: string;
  endpoint: string | null;
  operations: string[];
  fallbacks: string[];
};

const text = (value: unknown) => (typeof value === "string" ? value : "");

export function routeProfiles(routes: ModelRoute[]): RouteProfile[] {
  const profiles = new Map<string, RouteProfile>();
  for (const route of routes) {
    const profile = text(route.profile) || `${text(route.provider)}/${text(route.model)}`;
    let entry = profiles.get(profile);
    if (!entry) {
      entry = {
        profile,
        model: text(route.model),
        provider: text(route.provider),
        providerKind: text(route.provider_kind),
        endpoint: text(route.endpoint) || null,
        operations: [],
        fallbacks: [],
      };
      profiles.set(profile, entry);
    }
    const operation = text(route.operation);
    if (operation) entry.operations.push(operation);
    for (const fallback of Array.isArray(route.fallbacks) ? route.fallbacks : []) {
      if (typeof fallback === "string" && !entry.fallbacks.includes(fallback)) entry.fallbacks.push(fallback);
    }
  }
  return [...profiles.values()];
}

/** One row per operation a passed pre-flight check covered, with the route it resolved to. */
export function checkedRoutes(result: ModelCheckResult, routes: ModelRoute[]) {
  const byOperation = new Map(routes.map((route) => [text(route.operation), route]));
  return result.operations.map((operation) => ({ operation, route: byOperation.get(operation) }));
}

/** The model a routing plan sent an operation to, or "" when the plan does not name it. */
export function planModel(routes: ModelRoute[], operation: string): string {
  return text(routes.find((route) => route.operation === operation)?.model);
}
