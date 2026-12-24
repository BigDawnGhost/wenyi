import { describe, expect, it } from "vitest";
import {
  KNOWN_TERM_TYPES,
  MAX_PAGE_SIZE,
  draftIsComplete,
  lastPage,
  parseAliases,
  parseTermNotes,
  rowsPerPage,
  termBody,
  termDraft,
  termStatusLabel,
  termTypeChoices,
  termTypeLabel,
  emptyTerm,
} from "./glossary";

const t = (key: string) => `t:${key}`;

describe("term types", () => {
  it("labels known types and shows custom types as written", () => {
    expect(termTypeLabel("person", t)).toBe("t:glossary.person");
    expect(termTypeLabel("term", t)).toBe("t:common.terms");
    expect(termTypeLabel("creature", t)).toBe("creature");
    expect(termStatusLabel("conflict", t)).toBe("t:library.status.conflict");
    expect(termStatusLabel("", t)).toBe("—");
  });

  it("lists known types first, then sorted custom ones without duplicates", () => {
    expect(termTypeChoices(["zeta", "person", "", "alpha", "zeta"])).toEqual([...KNOWN_TERM_TYPES, "alpha", "zeta"]);
  });
});

describe("pagination", () => {
  it("fits whole rows below the header, within the endpoint limit", () => {
    expect(rowsPerPage(30 + 2 + 38 * 5 + 10, 30, 38)).toBe(5);
    expect(rowsPerPage(10, 30, 38)).toBe(1);
    expect(rowsPerPage(100_000, 30, 38)).toBe(MAX_PAGE_SIZE);
  });

  it("finds the last valid page", () => {
    expect(lastPage(0, 10)).toBe(0);
    expect(lastPage(10, 10)).toBe(0);
    expect(lastPage(11, 10)).toBe(1);
  });
});

describe("notes and aliases", () => {
  it("extracts fact texts and keeps other lines verbatim", () => {
    expect(parseTermNotes('[fact] {"text": "A detective"}\nplain line\n[fact] {broken')).toEqual(["A detective", "plain line", "[fact] {broken"]);
    expect(parseTermNotes("")).toEqual([]);
  });

  it("splits aliases on CJK and Latin separators", () => {
    expect(parseAliases("甲、乙, 丙，丁;甲\n")).toEqual(["甲", "乙", "丙", "丁"]);
  });
});

describe("term form", () => {
  it("round-trips a term into the request body", () => {
    const term = { ...emptyTerm(), source: " Poirot ", target: "波洛", aliases: ["Hercule"], type: "", gender: "male" };
    const draft = termDraft(term);
    expect(draft.type).toBe("term");
    expect(termBody({ ...draft, aliases: "Hercule、H. P." })).toEqual({
      source: "Poirot",
      target: "波洛",
      reading: "",
      type: "term",
      gender: "male",
      aliases: ["Hercule", "H. P."],
      note: "",
    });
  });

  it("requires a nonblank source and target", () => {
    expect(draftIsComplete(termDraft({ ...emptyTerm(), source: "a", target: " " }))).toBe(false);
    expect(draftIsComplete(termDraft({ ...emptyTerm(), source: "a", target: "b" }))).toBe(true);
  });
});
