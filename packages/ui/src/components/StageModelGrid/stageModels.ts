import type { RegisteredModel } from "../../model/types";

type Document = Record<string, unknown>;

/** The order thinking levels are offered in; unknown levels follow in the provider's order. */
const THINKING_ORDER = ["off", "minimal", "low", "medium", "high", "xhigh", "max"];

export type StageModelGroupId = "prepare" | "translation" | "review";

/** Which of the three book phases a routing operation belongs to (glossary extraction runs during translation). */
export function operationGroup(operation: string): StageModelGroupId {
  if (operation === "glossary.align_history") return "prepare";
  const prefix = operation.split(".")[0];
  if (prefix === "language" || prefix === "analysis" || prefix === "synopsis") return "prepare";
  if (prefix === "review" || prefix === "autofix") return "review";
  return "translation";
}

/** Thinking levels a registered model accepts, in display order; empty when it has none. */
export function thinkingLevels(registered: Record<string, RegisteredModel> | undefined, ref: string): string[] {
  const levels = registered?.[ref]?.thinking_levels;
  if (!Array.isArray(levels)) return [];
  return [
    ...THINKING_ORDER.filter((level) => levels.includes(level)),
    ...levels.filter((level) => !THINKING_ORDER.includes(level)),
  ];
}

/** The thinking level a route uses: its own override, else the model's default. */
export function routeThinking(route: Document, registered: Record<string, RegisteredModel> | undefined): string {
  const model = typeof route.model === "string" ? route.model : "";
  const value = route.thinking ?? registered?.[model]?.thinking_value ?? "";
  return typeof value === "string" ? value : "";
}

/**
 * A route after choosing `model` as its primary. Promoting a fallback removes it from the
 * fallback list, and a thinking override the new model cannot honour is cleared to `null`
 * (an omitted field would inherit the global route's override in a project).
 */
export function routeWithModel(route: Document, model: string, levels: string[]): Document {
  const next: Document = { ...route, model };
  if (Array.isArray(next.fallbacks)) next.fallbacks = next.fallbacks.filter((id) => id !== model);
  if (typeof next.thinking === "string" && !levels.includes(next.thinking)) next.thinking = null;
  return next;
}
