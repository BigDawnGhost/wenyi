import { expect, test, type Page } from "@playwright/test";
import { longChapter, pid } from "../../../../packages/ui/sandbox/fixtures";
import { ready, sent, sheet } from "../../../../packages/ui/tests/e2e/app";
import { openDesktop } from "./desktop";

async function setBackground(page: Page, background: boolean) {
  await page.evaluate((background) => {
    window.__WENYI_DESKTOP_BACKGROUND__ = background;
    window.dispatchEvent(new Event("wenyi:desktop-visibility"));
  }, background);
}

test("returning to the foreground reconciles state but keeps the loaded chapter windows", async ({ page }) => {
  const api = await openDesktop(page, {
    hash: "#/workbench/0",
    overrides: { [`/projects/${pid}/review/0`]: longChapter(0, 400) },
  });
  await ready(page);
  await expect(sheet(page).getByRole("button", { name: "Paragraph 1: show or hide actions" }))
    .toContainText("Long paragraph 0");
  const windows = () => sent(api, "GET", `/projects/${pid}/chapters/0/window`).length;
  const projectReads = () => api.requests.filter((request) =>
    request.method === "GET" && request.path === `/projects/${pid}`).length;
  // Let the initial reads settle before counting.
  await expect.poll(windows).toBeGreaterThan(0);
  await page.waitForTimeout(500);
  const windowsBefore = windows();
  const projectBefore = projectReads();

  await setBackground(page, true);
  await page.waitForTimeout(200);
  await setBackground(page, false);
  await expect.poll(projectReads).toBeGreaterThan(projectBefore);
  await page.waitForTimeout(500);
  expect(windows()).toBe(windowsBefore);
  await expect(sheet(page).getByRole("button", { name: "Paragraph 1: show or hide actions" }))
    .toContainText("Long paragraph 0");
});
