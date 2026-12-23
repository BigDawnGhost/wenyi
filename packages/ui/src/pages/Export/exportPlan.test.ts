import { describe, expect, it } from "vitest";
import { applicableOptions, automaticFormat, exportFileName, exportRequest, isExportInFlight, outputDefaults } from "./exportPlan";

describe("outputDefaults", () => {
  it("uses the configuration model's defaults when output is absent", () => {
    expect(outputDefaults(undefined)).toEqual({ bilingual: false, order: "target_first", aboutPage: true, preserveSourceStyle: false });
  });

  it("reads output.* from the effective configuration", () => {
    expect(
      outputDefaults({ output: { bilingual: true, bilingual_order: "source_first", about_page: false, bilingual_preserve_source_style: true } }),
    ).toEqual({ bilingual: true, order: "source_first", aboutPage: false, preserveSourceStyle: true });
  });
});

describe("automaticFormat", () => {
  it("mirrors the backend default", () => {
    expect(automaticFormat({ fmt: "docx", output_formats: ["epub", "docx"] })).toBe("docx");
    expect(automaticFormat({ fmt: "pdf", output_formats: ["epub", "pdf"] })).toBe("pdf");
    expect(automaticFormat({ fmt: "pdf", output_formats: ["epub"] })).toBe("epub");
    expect(automaticFormat({ fmt: "epub", output_formats: ["epub"] })).toBe("epub");
  });
});

describe("export options", () => {
  it("offers only the options the writer honours", () => {
    expect(applicableOptions("epub", false)).toEqual({ order: false, aboutPage: true, preserveSourceStyle: false });
    expect(applicableOptions("docx", true)).toEqual({ order: true, aboutPage: false, preserveSourceStyle: true });
    expect(applicableOptions("pdf", true)).toEqual({ order: true, aboutPage: false, preserveSourceStyle: false });
  });

  it("sends automatic as no format and drops inapplicable source styling", () => {
    const choices = { bilingual: true, order: "source_first" as const, aboutPage: true, preserveSourceStyle: true };
    expect(exportRequest("", "pdf", choices)).toEqual({
      format: undefined,
      bilingual: true,
      order: "source_first",
      about_page: true,
      preserve_source_style: false,
    });
    expect(exportRequest("html", "html", choices).preserve_source_style).toBe(true);
  });
});

describe("history helpers", () => {
  it("knows which records are still rendering", () => {
    expect(["pending", "running", "done", "error"].map((status) => isExportInFlight({ status }))).toEqual([true, true, false, false]);
  });

  it("takes the last path segment with either separator", () => {
    expect(exportFileName("exports/3/book.zh-bi.epub")).toBe("book.zh-bi.epub");
    expect(exportFileName("C:\\data\\book.zh.epub")).toBe("book.zh.epub");
    expect(exportFileName(null)).toBe("");
  });
});
