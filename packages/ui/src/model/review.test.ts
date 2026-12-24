import { describe, expect, it } from "vitest";
import { ApiError } from "../lib/http";
import { createTranslator } from "../i18n/catalog";
import type { ChapterSummary, SegmentRevision } from "./types";
import {
  allChaptersTranslated,
  autofixLines,
  historyEntries,
  issuesBySegment,
  issueTypeLabel,
  isStaleWrite,
  parseChapterIssues,
  precisionReason,
  summaryLabel,
} from "./review";

const en = createTranslator("en");
const zh = createTranslator("zh-CN");
const revision = (over: Partial<SegmentRevision>): SegmentRevision => ({
  id: "revision-1",
  kind: "translation",
  before: null,
  after: "初稿",
  created_at: "2026-01-01T00:00:00Z",
  ...over,
});

describe("historyEntries", () => {
  it("adds an initial → current comparison when no polish revision recorded both sides", () => {
    const entries = historyEntries([revision({})], "初稿", "定稿");
    expect(entries[0]).toMatchObject({ id: "initial-current-comparison", before: "初稿", after: "定稿", comparison: true });
    expect(entries).toHaveLength(2);
  });

  it("keeps the recorded history when a polish revision exists or nothing changed", () => {
    const polished = [revision({ kind: "polish", before: "初稿", after: "定稿" })];
    expect(historyEntries(polished, "初稿", "定稿")).toBe(polished);
    expect(historyEntries([], "同稿", "同稿")).toEqual([]);
  });

  it("treats a saved empty translation as a value, not as missing", () => {
    expect(historyEntries([], "初稿", "")[0]).toMatchObject({ before: "初稿", after: "" });
    expect(historyEntries([], "初稿", null)).toEqual([]);
    expect(historyEntries([], null, "定稿")).toEqual([]);
  });
});

describe("chapter issues", () => {
  it("keeps findings with an integer segment index and groups them by paragraph", () => {
    const issues = parseChapterIssues([
      { index: 4, text_position: 3, type: "term", detail: "a", suggestion: "b", issue_key: "k1" },
      { index: 4, type: "style" },
      { index: "4" },
      { detail: "no index" },
    ]);
    expect(issues).toHaveLength(2);
    expect(issues[0]).toEqual({ index: 4, position: 3, type: "term", detail: "a", suggestion: "b", key: "k1" });
    expect(issues[1]).toMatchObject({ position: null, key: null, detail: "" });
    expect(issuesBySegment(issues).get(4)).toHaveLength(2);
  });

  it("labels known issue types and keeps unknown identifiers visible", () => {
    expect(issueTypeLabel("omission", zh)).toBe("漏译");
    expect(issueTypeLabel("custom_kind", en)).toBe("custom_kind");
    expect(issueTypeLabel("", en)).toBe("Review issue");
  });
});

describe("optimistic concurrency", () => {
  it("recognizes a stale write but not a busy project or another failure", () => {
    expect(isStaleWrite(new ApiError({ status: 409, detail: "This paragraph changed" }))).toBe(true);
    expect(isStaleWrite(new ApiError({ status: 409, code: "project_busy", detail: "busy" }))).toBe(false);
    expect(isStaleWrite(new ApiError({ status: 500, detail: "boom" }))).toBe(false);
    expect(isStaleWrite(new Error("offline"))).toBe(false);
  });
});

describe("labels", () => {
  it("localizes precision reasons and falls back to no archive", () => {
    expect(precisionReason("corrupt", zh)).toBe("精修记录校验失败。");
    expect(precisionReason(null, en)).toBe(en("workbench.drafts.reason.no_archive"));
    expect(precisionReason("unexpected", en)).toBe(en("workbench.drafts.reason.no_archive"));
  });

  it("names known summary counters and keeps unknown ones", () => {
    expect(summaryLabel("issue_count", zh)).toBe("最终问题数");
    expect(summaryLabel("future_counter", en)).toBe("future_counter");
  });

  it("summarizes autofix results only when present", () => {
    expect(autofixLines({}, en)).toEqual([]);
    expect(autofixLines({ status: "completed", applied_segment_count: 2, applied_change_count: 1 }, zh)).toEqual([
      "自动修复：completed · 已应用段数 2",
      "已应用修订建议：1",
    ]);
  });
});

describe("allChaptersTranslated", () => {
  const chapter = (status: string): ChapterSummary => ({ index: 0, title: "", title_translated: null, status, word_count: 1, target_word_count: 1 });
  it("needs at least one chapter and every chapter done", () => {
    expect(allChaptersTranslated([])).toBe(false);
    expect(allChaptersTranslated([chapter("done"), chapter("pending")])).toBe(false);
    expect(allChaptersTranslated([chapter("done"), chapter("done")])).toBe(true);
  });
});
