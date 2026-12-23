// parseGlossaryCsv turns the exported CSV back into terms, so its quoting rules are pinned here.
import { describe, expect, it } from "vitest";
import {
  GlossaryFileError,
  LOOKUP_BATCH,
  MAX_GLOSSARY_IMPORT_BYTES,
  glossaryImportBody,
  importConflicts,
  lookupBatches,
  parseGlossaryCsv,
  parseGlossaryFile,
  selectImported,
} from "./glossary-import";

const bytes = (text: string | null) => new TextEncoder().encode(text ?? "").length;

const term = (overrides: Record<string, unknown>) => ({
  source: "",
  target: "",
  reading: "",
  type: "term",
  gender: "",
  note: "",
  aliases: [],
  ...overrides,
});

describe("parseGlossaryCsv", () => {
  it("maps columns by header name, not by position", () => {
    const [parsed] = parseGlossaryCsv("target,source,type\n譯名,原文,person\n");
    expect(parsed).toEqual(term({ source: "原文", target: "譯名", type: "person" }));
  });

  it("keeps commas, newlines and doubled quotes inside quoted cells", () => {
    const [parsed] = parseGlossaryCsv('source,target,note\n"A, B","line1\nline2","say ""hi"""\n');
    expect(parsed.source).toBe("A, B");
    expect(parsed.target).toBe("line1\nline2");
    expect(parsed.note).toBe('say "hi"');
  });

  it("drops a UTF-8 BOM from the first header", () => {
    const [parsed] = parseGlossaryCsv("﻿source,target\n原文,譯名\n");
    expect(parsed.source).toBe("原文");
  });

  it("drops blank and separator-only lines instead of importing empty terms", () => {
    expect(parseGlossaryCsv("source,target\n\n原文,譯名\n,\n")).toEqual([term({ source: "原文", target: "譯名" })]);
  });

  it("splits aliases on the pipe separator and drops empties", () => {
    const [parsed] = parseGlossaryCsv("source,target,aliases\n原文,譯名,a||b\n");
    expect(parsed.aliases).toEqual(["a", "b"]);
  });

  it("fails on an unterminated quote instead of importing partial rows", () => {
    expect(() => parseGlossaryCsv('source,target\n"原文,譯名\n')).toThrow(GlossaryFileError);
    try {
      parseGlossaryCsv('source,target\n"原文,譯名\n');
    } catch (error) {
      expect((error as GlossaryFileError).problem).toBe("unclosed-quote");
    }
  });

  it("falls back to the generic term type without a type column", () => {
    const [parsed] = parseGlossaryCsv("source,target\n原文,譯名\n");
    expect(parsed.type).toBe("term");
  });
});

describe("parseGlossaryFile", () => {
  const problem = (name: string, text: string) => {
    try {
      parseGlossaryFile(name, text);
    } catch (error) {
      return (error as GlossaryFileError).problem;
    }
    return null;
  };

  it("reads CSV by extension and JSON otherwise", () => {
    expect(parseGlossaryFile("Terms.CSV", "source,target\na,b\n")).toHaveLength(1);
    expect(parseGlossaryFile("terms.json", '[{"source":"a","target":"b"}]')).toEqual([{ source: "a", target: "b" }]);
  });

  it("names the problem with an unusable file", () => {
    expect(problem("terms.json", "{")).toBe("invalid-json");
    expect(problem("terms.json", '{"source":"a"}')).toBe("not-a-list");
    expect(problem("terms.json", '[{"source":"a"}]')).toBe("not-a-list");
    expect(problem("terms.json", "[]")).toBe("empty");
    expect(problem("terms.csv", "source,target\n")).toBe("empty");
  });
});

describe("import conflicts", () => {
  const items = [
    { source: "A", target: "新" },
    { source: "B", target: "乙" },
    { source: "A", target: "又" },
  ];

  it("lists each existing source once, defaulting to overwrite", () => {
    expect(importConflicts(items, [{ source: "A", target: "旧" }])).toEqual([
      { source: "A", existingTarget: "旧", importedTarget: "新", overwrite: true },
    ]);
  });

  it("drops every entry of a skipped source", () => {
    const conflicts = importConflicts(items, [{ source: "A", target: "旧" }]).map((conflict) => ({ ...conflict, overwrite: false }));
    expect(selectImported(items, conflicts)).toEqual([{ source: "B", target: "乙" }]);
  });

  it("batches distinct sources for the lookup endpoint", () => {
    const many = Array.from({ length: LOOKUP_BATCH + 1 }, (_, index) => ({ source: `s${index}`, target: "t" }));
    expect(lookupBatches([...many, ...many]).map((batch) => batch.length)).toEqual([LOOKUP_BATCH, 1]);
  });
});

describe("glossaryImportBody", () => {
  it("counts the UTF-8 bytes, JSON envelope and separators against the limit", () => {
    const terms: { source: string; target: string; note?: string }[] = [
      { source: "原文", target: "譯名" },
      { source: "a", target: "b" },
    ];
    const remaining = MAX_GLOSSARY_IMPORT_BYTES - bytes(glossaryImportBody(terms));
    terms[0].note = "字".repeat(Math.floor(remaining / 3)) + "x".repeat(remaining % 3);
    expect(bytes(glossaryImportBody(terms))).toBe(MAX_GLOSSARY_IMPORT_BYTES);

    terms[0].note += "x";
    expect(terms.every((entry) => glossaryImportBody([entry]) !== null)).toBe(true);
    expect(glossaryImportBody(terms)).toBeNull();
  });

  it("refuses a single entry that exceeds the limit after JSON escaping", () => {
    expect(glossaryImportBody([{ source: "a", target: "b", note: "\\".repeat(MAX_GLOSSARY_IMPORT_BYTES / 2) }])).toBeNull();
  });
});
