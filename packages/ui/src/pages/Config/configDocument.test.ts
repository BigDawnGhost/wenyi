import { describe, expect, it } from "vitest";
import type { ModelRoute, RegisteredModel } from "../../model/types";
import {
  checkedRoutes,
  isPrecisionMode,
  outputPreferences,
  planModel,
  routeModel,
  routeProfiles,
  routeThinking,
  saveBody,
  thinkingLevels,
  withField,
  withRouteModel,
  withRouteThinking,
} from "./configDocument";

const registered = (levels: string[]): RegisteredModel => ({
  provider: "p",
  model: "m",
  thinking_levels: levels,
  thinking_value: null,
});

describe("withField", () => {
  it("changes one field and keeps the rest of the section and document", () => {
    const document = { pipeline: { polish: false, prompt_genre: "academic" }, output: { about_page: true } };
    const next = withField(document, "pipeline", "polish", true);
    expect(next).toEqual({ pipeline: { polish: true, prompt_genre: "academic" }, output: { about_page: true } });
    expect(document.pipeline.polish).toBe(false);
  });

  it("creates a missing section", () => {
    expect(withField({}, "output", "bilingual_order", "source_first")).toEqual({
      output: { bilingual_order: "source_first" },
    });
  });
});

describe("withRouteModel", () => {
  const document = {
    llm: {
      routes: {
        "translation.body": { model: "a/one", fallbacks: ["b/two", "c/three"], thinking: "high" },
        "polish.body": { model: "a/one" },
      },
      budget: { max_cost: 1 },
    },
  };

  it("routes the operation to the new model and keeps other routes and budget", () => {
    const next = withRouteModel(document, "polish.body", "b/two", {});
    expect(routeModel(next, "polish.body")).toBe("b/two");
    expect(routeModel(next, "translation.body")).toBe("a/one");
    expect((next.llm as Record<string, unknown>).budget).toEqual({ max_cost: 1 });
  });

  it("drops a promoted fallback from the fallback list", () => {
    const next = withRouteModel(document, "translation.body", "b/two", { "b/two": registered(["high"]) });
    const route = ((next.llm as Record<string, unknown>).routes as Record<string, Record<string, unknown>>)[
      "translation.body"
    ];
    expect(route.fallbacks).toEqual(["c/three"]);
    expect(route.thinking).toBe("high");
  });

  it("clears a thinking level the new model does not offer instead of omitting it", () => {
    const next = withRouteModel(document, "translation.body", "c/three", { "c/three": registered(["low"]) });
    const route = ((next.llm as Record<string, unknown>).routes as Record<string, Record<string, unknown>>)[
      "translation.body"
    ];
    expect(route).toHaveProperty("thinking", null);
  });
});

describe("thinking levels", () => {
  const models = { "a/one": { ...registered(["high", "custom", "off", "low"]), thinking_value: "low" } };

  it("orders a model's levels weakest first and keeps unknown levels at the end", () => {
    expect(thinkingLevels(models, "a/one")).toEqual(["off", "low", "high", "custom"]);
    expect(thinkingLevels(models, "missing/model")).toEqual([]);
  });

  it("reads a route's own level, else the model's registered value", () => {
    const document = { llm: { routes: { "translation.body": { model: "a/one" } } } };
    expect(routeThinking(document, "translation.body", models)).toBe("low");
    const chosen = withRouteThinking(document, "translation.body", "high");
    expect(routeThinking(chosen, "translation.body", models)).toBe("high");
    expect(routeModel(chosen, "translation.body")).toBe("a/one");
  });
});

describe("outputPreferences", () => {
  it("applies the backend defaults", () => {
    expect(outputPreferences({})).toEqual({ bilingualOrder: "target_first", aboutPage: true, preserveSourceStyle: false });
  });

  it("reads saved values", () => {
    expect(
      outputPreferences({
        output: { bilingual_order: "source_first", about_page: false, bilingual_preserve_source_style: true },
      }),
    ).toEqual({ bilingualOrder: "source_first", aboutPage: false, preserveSourceStyle: true });
  });
});

describe("isPrecisionMode", () => {
  it("is true only for three-draft synthesis", () => {
    expect(isPrecisionMode({ pipeline: { translation_mode: "three_draft_synthesis" } })).toBe(true);
    expect(isPrecisionMode({ pipeline: { translation_mode: "standard" } })).toBe(false);
    expect(isPrecisionMode({})).toBe(false);
  });
});

describe("saveBody", () => {
  it("prefers the YAML draft, even when it is empty", () => {
    expect(saveBody({ a: 1 }, "")).toBe("");
  });

  it("serializes a structured draft as JSON, which YAML accepts", () => {
    expect(JSON.parse(saveBody({ pipeline: { polish: true } }, undefined) ?? "")).toEqual({ pipeline: { polish: true } });
  });

  it("has nothing to send without a draft", () => {
    expect(saveBody(undefined, undefined)).toBeUndefined();
  });
});

const route = (operation: string, profile: string, extra: Partial<ModelRoute> = {}): ModelRoute => ({
  operation,
  profile,
  provider: profile.split("/")[0],
  provider_kind: "openai",
  model: profile.split("/")[1],
  endpoint: null,
  ...extra,
});

describe("routeProfiles", () => {
  it("groups operations by profile in first-seen order and merges fallbacks", () => {
    const profiles = routeProfiles([
      route("translation.body", "a/one", { fallbacks: ["b/two"] }),
      route("review.scan", "b/two", { endpoint: "https://example.test/v1" }),
      route("polish.body", "a/one", { fallbacks: ["b/two", "c/three"] }),
    ]);
    expect(profiles.map((profile) => profile.profile)).toEqual(["a/one", "b/two"]);
    expect(profiles[0]).toMatchObject({
      operations: ["translation.body", "polish.body"],
      fallbacks: ["b/two", "c/three"],
      endpoint: null,
    });
    expect(profiles[1]).toMatchObject({ operations: ["review.scan"], endpoint: "https://example.test/v1" });
  });
});

describe("checkedRoutes and planModel", () => {
  const routes = [route("translation.body", "a/one"), route("review.scan", "b/two")];

  it("pairs each checked operation with its resolved route", () => {
    const rows = checkedRoutes({ valid: true, operations: ["review.scan", "language.detect"] }, routes);
    expect(rows.map((row) => [row.operation, row.route?.profile])).toEqual([
      ["review.scan", "b/two"],
      ["language.detect", undefined],
    ]);
  });

  it("names the model a plan used for an operation", () => {
    expect(planModel(routes, "translation.body")).toBe("one");
    expect(planModel(routes, "polish.body")).toBe("");
  });
});
