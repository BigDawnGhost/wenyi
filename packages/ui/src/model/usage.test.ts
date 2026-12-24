import { describe, expect, it } from "vitest";
import { createTranslator } from "../i18n/catalog";
import type { Stats } from "./types";
import { advanceTiming, cacheRate, formatDuration, runStatusLabel, timingRuns, tokenParts, usageRows } from "./usage";

const en = createTranslator("en");
const zh = createTranslator("zh-CN");

describe("formatDuration", () => {
  it("speaks the interface language", () => {
    expect(formatDuration(12.34, en)).toBe("12.3 s");
    expect(formatDuration(125, en)).toBe("2 min 5 s");
    expect(formatDuration(3725, en)).toBe("1 h 2 min 5 s");
    expect(formatDuration(125, zh)).toBe("2 分 5 秒");
    expect(formatDuration(3725, zh)).toBe("1 小时 2 分 5 秒");
  });

  it("reads unknown values as a dash", () => {
    expect(formatDuration(undefined, en)).toBe("—");
    expect(formatDuration(-1, en)).toBe("—");
    expect(formatDuration(Number.NaN, en)).toBe("—");
  });
});

describe("token parts", () => {
  it("splits reported cache counters and keeps unreported ones unknown", () => {
    const parts = tokenParts({
      prompt_tokens: 100,
      completion_tokens: 20,
      total_tokens: 120,
      cache_hit_tokens: 60,
      cache_write_tokens: 10,
      uncached_tokens: 20,
      cache_unknown_tokens: 10,
    });
    expect(parts).toMatchObject({ input: 100, output: 20, other: 0, cachedInput: 60, writtenInput: 10, uncachedInput: 20, unknownInput: 10 });
    expect(cacheRate({ prompt_tokens: 100, cache_hit_tokens: 60, cache_unknown_tokens: 40 })).toBe(0.6);
    // A legacy ledger without hit reports has no cache rate at all.
    expect(cacheRate({ prompt_tokens: 100 })).toBeUndefined();
  });

  it("rejects cache counters that exceed the input", () => {
    const parts = tokenParts({ prompt_tokens: 10, cache_hit_tokens: 30, cache_unknown_tokens: 0 });
    expect(parts.cachedInput).toBeUndefined();
    expect(parts.unknownInput).toBe(10);
  });
});

describe("usageRows", () => {
  it("combines model identities that share a label and sorts by total", () => {
    const rows = usageRows(
      {
        by_model: {
          "a|t=0.2": { calls: 1, prompt_tokens: 10, completion_tokens: 5, total_tokens: 15 },
          "a|t=0.7": { calls: 2, prompt_tokens: 20, completion_tokens: 5, total_tokens: 25 },
          b: { calls: 1, prompt_tokens: 100, completion_tokens: 10, total_tokens: 110 },
        },
        labels: { "a|t=0.2": "model-a", "a|t=0.7": "model-a" },
      },
      "by_model",
    );
    expect(rows.map((row) => [row.id, row.label, row.slot.calls, row.slot.total_tokens])).toEqual([
      ["b", null, 1, 110],
      ["a|t=0.2", "model-a", 3, 40],
    ]);
  });

  it("returns no rows for a missing grouping", () => {
    expect(usageRows({}, "by_stage")).toEqual([]);
  });
});

describe("run timing", () => {
  const stats: Stats = {
    timing: {
      total_seconds: 100,
      runs: [
        { id: "old", operation: "workflow", status: "completed", started_at: "2026-01-01T00:00:00Z", elapsed_seconds: 40 },
        { id: "new", operation: "workflow", status: "running", started_at: "2026-01-02T00:00:00Z", elapsed_seconds: 60 },
      ],
    },
    live: { run_id: "r", updated_at: "2026-01-02T00:01:00Z", valid_for_seconds: 10 },
  };

  it("lists runs newest first", () => {
    expect(timingRuns(stats.timing).map((run) => run.id)).toEqual(["new", "old"]);
    expect(timingRuns(undefined)).toEqual([]);
  });

  it("advances running clocks no further than the snapshot stays valid", () => {
    expect(advanceTiming(stats, 3)?.total_seconds).toBe(103);
    expect(advanceTiming(stats, 30)?.runs?.find((run) => run.id === "new")?.elapsed_seconds).toBe(70);
    expect(advanceTiming(stats, 30)?.runs?.find((run) => run.id === "old")?.elapsed_seconds).toBe(40);
    // Without live metadata the saved ledger is shown as it is.
    expect(advanceTiming({ timing: stats.timing }, 30)).toBe(stats.timing);
  });

  it("labels run statuses and keeps unfamiliar ones visible", () => {
    expect(runStatusLabel("completed", en)).toBe("Completed");
    expect(runStatusLabel("interrupted", zh)).toBe("已中断");
    expect(runStatusLabel("mystery", en)).toBe("mystery");
  });
});
