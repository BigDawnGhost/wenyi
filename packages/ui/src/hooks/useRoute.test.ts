import { describe, expect, it } from "vitest";
import { hashFor, parseHash } from "./useRoute";

describe("hash routes", () => {
  it("parses every top-level view, including export", () => {
    for (const name of ["overview", "workbench", "library", "export", "events", "config"] as const) {
      expect(parseHash(`#/${name}`)).toEqual({ name });
    }
    expect(parseHash("#/settings")).toEqual({ name: "settings", section: "general" });
  });

  it("addresses each settings section and folds old section links into their new home", () => {
    expect(parseHash("#/settings/providers")).toEqual({ name: "settings", section: "providers" });
    expect(parseHash("#/settings/updates")).toEqual({ name: "settings", section: "updates" });
    expect(parseHash("#/settings/mineru")).toEqual({ name: "settings", section: "pdf" });
    expect(parseHash("#/settings/plugins")).toEqual({ name: "settings", section: "pdf" });
    expect(parseHash("#/settings/nowhere")).toEqual({ name: "settings", section: "general" });
    expect(hashFor({ name: "settings", section: "general" })).toBe("#/settings");
    expect(hashFor({ name: "settings", section: "advanced" })).toBe("#/settings/advanced");
    expect(hashFor({ name: "settings" })).toBe("#/settings");
  });

  it("falls back to the overview for empty or unknown hashes", () => {
    expect(parseHash("")).toEqual({ name: "overview" });
    expect(parseHash("#/")).toEqual({ name: "overview" });
    expect(parseHash("#/nowhere")).toEqual({ name: "overview" });
    expect(parseHash("#/constructor")).toEqual({ name: "overview" });
  });

  it("keeps chapter and library tab parameters", () => {
    expect(parseHash("#/workbench/12")).toEqual({ name: "workbench", chapter: 12 });
    expect(parseHash("#/workbench/x")).toEqual({ name: "workbench" });
    expect(parseHash("#/library/style")).toEqual({ name: "library", tab: "style" });
    expect(parseHash("#/library/unknown")).toEqual({ name: "library" });
  });

  it("redirects legacy hashes to their new home", () => {
    expect(parseHash("#/proofreading/3")).toEqual({ name: "workbench", chapter: 3 });
    expect(parseHash("#/review")).toEqual({ name: "workbench" });
    expect(parseHash("#/glossary")).toEqual({ name: "library", tab: "terms" });
    expect(parseHash("#/library/synopsis")).toEqual({ name: "library", tab: "summary" });
    expect(parseHash("#/export")).toEqual({ name: "export" });
  });

  it("round-trips routes through their hash", () => {
    const routes = [
      { name: "export" as const },
      { name: "workbench" as const, chapter: 4 },
      { name: "library" as const, tab: "summary" as const },
    ];
    for (const route of routes) expect(parseHash(hashFor(route))).toEqual(route);
    expect(hashFor({ name: "library", tab: "terms" })).toBe("#/library");
  });
});
