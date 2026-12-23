import { describe, expect, it } from "vitest";
import { createTranslator } from "../i18n/catalog";
import { badgeFor, describeEvent, eventCategory, formatEventTime, payloadEntries } from "./events";
import type { EventOut } from "./types";

const en = createTranslator("en");
const zh = createTranslator("zh-CN");
const event = (type: string, payload: Record<string, unknown>): EventOut => ({ id: 1, type, payload, created_at: null });

describe("describeEvent", () => {
  it("reads zero-based chapters one-based in both languages", () => {
    const done = event("chapter_done", { chapter: 2, title: "The Road", segment_count: 40 });
    expect(describeEvent(done, en, "en")).toBe("Chapter 3 “The Road” translated (paragraphs: 40)");
    expect(describeEvent(done, zh, "zh-CN")).toBe("第 3 章《The Road》翻译完成（40 段）");
  });

  it("translates known reasons and operations, and keeps unknown ones", () => {
    const failed = event("llm_request_failed", { operation: "translation.body", error_category: "rate_limit", status_code: 429 });
    expect(describeEvent(failed, en, "en")).toBe("Request failed Translate chapters in batches · rate limited (HTTP 429)");
    const odd = event("llm_request_failed", { operation: "custom.op", error_category: "weird" });
    expect(describeEvent(odd, en, "en")).toBe("Request failed custom.op · weird");
  });

  it("shows only the first line of a pipeline error", () => {
    const error = event("pipeline_error", { kind: "translation", error: "Boom\nTraceback (most recent call last):\n  File x" });
    expect(describeEvent(error, en, "en")).toBe("Task failed (Book translation): Boom");
  });

  it("falls back to the event type for unknown events", () => {
    expect(describeEvent(event("brand_new_event", {}), en, "en")).toBe("brand_new_event");
  });
});

describe("badges and categories", () => {
  it("labels known events and keeps an unknown identifier visible", () => {
    expect(badgeFor("pipeline_error", en)).toEqual({ tone: "danger", label: "Failed" });
    expect(badgeFor("llm_retry_wait", zh)).toEqual({ tone: "warning", label: "请求重试" });
    expect(badgeFor("brand_new_event", en)).toEqual({ tone: "neutral", label: "brand" });
    expect(eventCategory("llm_usage")).toBe("usage");
    expect(eventCategory("brand_new_event")).toBe("prepare");
  });
});

describe("payload", () => {
  it("never shows server tracebacks", () => {
    expect(payloadEntries({ error: "x", traceback: "…", error_traceback: "…", chapter: 1 })).toEqual([
      ["error", "x"],
      ["chapter", 1],
    ]);
  });

  it("formats times in the interface locale", () => {
    expect(formatEventTime(null, "en")).toBe("—");
    expect(formatEventTime("not a date", "en")).toBe("not a date");
    expect(formatEventTime("2026-03-04T05:06:07Z", "en")).toMatch(/03\/04/);
  });
});
