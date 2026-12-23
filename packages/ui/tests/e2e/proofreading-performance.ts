import { expect, test, type Page } from "@playwright/test";
import { longChapter, pid, type FakeApi } from "../../sandbox/fixtures";
import { ready, sent, sheet } from "./app";

/** Opens the app the way one host serves it. */
export type OpenHost = (
  page: Page,
  options: { hash: string; overrides: Record<string, unknown> },
) => Promise<FakeApi>;

/**
 * Nightly timing benchmark for the proofreading reader, registered by each host's
 * `proofreading-performance.spec.ts`. Both playwright configs run it only with PLAYWRIGHT_PERF=1,
 * in a single-worker project, so pull requests never wait on it.
 */
export function registerPerformanceTests(open: OpenHost) {
  // Synthetic, offline text: never load a user's book.
  const count = Number(process.env.PERF_PARAGRAPHS || 20000);
  if (!Number.isInteger(count) || count < 1000 || count > 100000)
    throw new Error("PERF_PARAGRAPHS must be an integer between 1000 and 100000");
  const chapter = longChapter(0, count);

  test("a very large chapter stays windowed while reading, scrolling and editing", async ({ page }, info) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.addInitScript(() => {
      const longTasks: number[] = [];
      Object.assign(window, { __longTasks: longTasks });
      new PerformanceObserver((list) => {
        longTasks.push(...list.getEntries().map((entry) => entry.duration));
      }).observe({ type: "longtask", buffered: true });
    });
    const card = (number: number) =>
      sheet(page).getByRole("button", { name: `Paragraph ${number.toLocaleString("en-US")}: show or hide actions` });
    const items = sheet(page).getByRole("list", { name: "Paragraphs" }).getByRole("listitem");

    const start = Date.now();
    const api = await open(page, { hash: "#/workbench/0", overrides: { [`/projects/${pid}/review/0`]: chapter } });
    await ready(page);
    // The test's own deadline bounds cold start; this is a measurement, not a 5 s SLA.
    await expect(card(1)).toContainText("Long paragraph 0", { timeout: info.timeout });
    const firstRenderMs = Date.now() - start;
    const mountedRows = await items.count();
    expect(mountedRows).toBeGreaterThan(0);
    expect(mountedRows).toBeLessThan(200);

    const reader = sheet(page).locator(".rv-reader");
    const frames = await reader.evaluate(async (scroller) => {
      const intervals: number[] = [];
      let previous = performance.now();
      for (let i = 0; i < 120; i++) {
        await new Promise<void>((resolve) => requestAnimationFrame((now) => {
          intervals.push(now - previous);
          previous = now;
          scroller.scrollTop += 240;
          resolve();
        }));
      }
      return intervals.slice(1).sort((a, b) => a - b);
    });
    expect(await items.count()).toBeLessThan(200);

    const jumpStart = Date.now();
    await reader.evaluate((scroller) => { scroller.scrollTop = scroller.scrollHeight; });
    await expect(card(count)).toContainText(`Long paragraph ${count - 1}`, { timeout: info.timeout });
    const jumpMs = Date.now() - jumpStart;
    expect(await items.count()).toBeLessThan(200);
    const windows = sent(api, "GET", `/projects/${pid}/chapters/0/window`).length;
    // Jumping to the end skips the blocks in between instead of reading the whole chapter.
    expect(windows).toBeLessThan(Math.ceil(count / 128) / 4);

    const openStart = Date.now();
    await card(count).click();
    const last = items.last();
    await last.getByRole("button", { name: "Edit translation", exact: true }).click();
    const field = last.getByLabel("Translation draft");
    await expect(field).toHaveValue(`Long paragraph ${count - 1}`);
    const openMs = Date.now() - openStart;
    const inputStart = Date.now();
    await field.fill("Unsaved mixed draft 草稿");
    await expect(field).toHaveValue("Unsaved mixed draft 草稿");
    const inputMs = Date.now() - inputStart;

    const longTasks = await page.evaluate(() => (window as unknown as { __longTasks: number[] }).__longTasks);
    const result = {
      count, mountedRows, firstRenderMs, jumpMs, openMs, inputMs, windows,
      rafP95Ms: frames[Math.floor(frames.length * 0.95)], rafMaxMs: frames.at(-1),
      longTaskCount: longTasks.length,
      longTaskTotalMs: longTasks.reduce((sum, value) => sum + value, 0),
    };
    console.log(JSON.stringify(result));
    await info.attach("performance.json", { body: JSON.stringify(result, null, 2), contentType: "application/json" });
  });
}
