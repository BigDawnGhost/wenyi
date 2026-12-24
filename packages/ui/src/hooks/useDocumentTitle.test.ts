import { describe, expect, it } from "vitest";
import { createTranslator } from "../i18n/catalog";
import { documentTitle } from "./useDocumentTitle";

describe("documentTitle", () => {
  const en = createTranslator("en");
  const zh = createTranslator("zh-CN");

  it("names the view and the project in the interface language", () => {
    expect(documentTitle("export", "Pale Fire", en)).toBe("Export · Pale Fire — Wenyi");
    expect(documentTitle("overview", "Pale Fire", zh)).toBe("项目总览 · wenyi（Pale Fire）");
  });

  it("leaves the project out of the global settings page and before one is known", () => {
    expect(documentTitle("settings", "Pale Fire", en)).toBe("Settings · Wenyi");
    expect(documentTitle("workbench", undefined, en)).toBe("Proofreading · Wenyi");
  });
});
