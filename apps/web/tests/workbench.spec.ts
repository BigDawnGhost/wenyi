import { expect, test, type Page } from "@playwright/test";
import { chapterTexts, longChapter, pid, reviewRun } from "../../../packages/ui/sandbox/fixtures";
import { openApp, ready, sent, sheet, viewTab } from "../../../packages/ui/tests/e2e/app";

const paragraphs = (page: Page) => sheet(page).getByRole("list", { name: "Paragraphs" });
const card = (page: Page, number: number) =>
  sheet(page).getByRole("button", { name: `Paragraph ${number}: show or hide actions` });

async function openEditor(page: Page, number: number) {
  await card(page, number).click();
  const item = paragraphs(page).getByRole("listitem").nth(number - 1);
  await item.getByRole("button", { name: "Edit translation", exact: true }).click();
  const field = item.getByLabel("Translation", { exact: true });
  await expect(field).toBeVisible();
  return { item, field };
}

test("the chapter locator opens chapters and edits save themselves with the expected target", async ({ page }) => {
  const api = await openApp(page, { hash: "#/workbench/0" });
  await ready(page);
  await expect(sheet(page).getByRole("heading", { level: 2, name: "Chapter One: Departure" })).toBeVisible();
  await expect(paragraphs(page).getByRole("listitem")).toHaveCount(3);
  await expect(sheet(page).getByText("End of chapter · 3 paragraphs")).toBeVisible();

  await sheet(page).getByRole("navigation", { name: "Chapter locator" })
    .getByRole("button", { name: "Chapter Two: The Road" }).click();
  await expect(page).toHaveURL(/#\/workbench\/1$/);
  await expect(sheet(page).getByRole("heading", { level: 2, name: "Chapter Two: The Road" })).toBeVisible();
  await expect(paragraphs(page)).toContainText("The road begins");
  await page.goBack();
  await expect(sheet(page).getByRole("heading", { level: 2, name: "Chapter One: Departure" })).toBeVisible();

  const { item, field } = await openEditor(page, 1);
  await expect(field).toHaveValue("Original translation");
  await field.fill("A revised first paragraph");
  await expect(item.getByText("Saves when you stop typing or leave the field")).toBeVisible();
  const saves = () => sent(api, "PUT", `/projects/${pid}/review/0/segments/0`).map((request) => JSON.parse(request.body!));
  expect(saves()).toHaveLength(0);
  await field.blur();
  await expect(item.getByText("Saved", { exact: true })).toBeVisible();
  await expect(card(page, 1)).toContainText("A revised first paragraph");
  expect(saves()).toEqual([{ target: "A revised first paragraph", expected_target: "Original translation" }]);

  // Leaving the chapter while typing saves too.
  await field.fill("Revised once more");
  await viewTab(page, "Overview").click();
  await expect.poll(saves).toHaveLength(2);
  expect(saves()[1]).toEqual({ target: "Revised once more", expected_target: "A revised first paragraph" });
  await viewTab(page, "Proofread").click();
  await expect(card(page, 1)).toContainText("Revised once more");
});

test("a paragraph changed elsewhere keeps the edit until the person decides", async ({ page }) => {
  const api = await openApp(page, { hash: "#/workbench/0" });
  await ready(page);
  const { item, field } = await openEditor(page, 2);
  await field.fill("My careful draft");

  // Someone else saves the same paragraph before this draft is sent.
  const chapter = chapterTexts[0];
  api.state.writes[`/projects/${pid}/review/0`] = {
    ...chapter,
    segments: chapter.segments.map((s) => (s.index === 1 ? { ...s, target: "Changed elsewhere" } : s)),
  };
  // Whichever notices first, the reader's update poll or the save itself, reports the change.
  await field.blur();
  await expect(item.getByRole("status").filter({ hasText: "This changed elsewhere while you were editing." })).toBeVisible();
  await expect(item.getByRole("status").filter({ hasText: "Changed elsewhere" })).toBeVisible();
  await expect(field).toHaveValue("My careful draft");

  await item.getByRole("button", { name: "Use my edit" }).click();
  await expect(item.getByText("Saved", { exact: true })).toBeVisible();
  const expected = sent(api, "PUT", `/projects/${pid}/review/0/segments/1`).map((s) => JSON.parse(s.body!).expected_target);
  // A stale save carried the translation the edit started from; the kept edit names the latest one.
  expect(expected.at(-1)).toBe("Changed elsewhere");
  expect(expected.slice(0, -1).every((target) => target === "Second paragraph")).toBe(true);
  await expect(card(page, 2)).toContainText("My careful draft");
});

test("revision history fills the editor and precision drafts explain why they are missing", async ({ page }) => {
  await openApp(page, {
    hash: "#/workbench/0",
    overrides: {
      [`/projects/${pid}/review/0/segments/0/history`]: [
        { id: "r2", kind: "manual", before: "First draft", after: "Original translation", created_at: "2026-10-05T10:00:00Z" },
        { id: "r1", kind: "translation", before: null, after: "First draft", created_at: "2026-10-05T09:00:00Z" },
      ],
    },
  });
  await ready(page);
  await card(page, 1).click();
  const item = paragraphs(page).getByRole("listitem").first();
  await expect(item.getByText("Revision history (2, newest first)")).toBeVisible();
  await expect(item).toContainText("Manual edit");
  await item.getByRole("button", { name: "Use this version" }).last().click();
  await expect(item.getByLabel("Translation", { exact: true })).toHaveValue("First draft");

  await item.getByRole("button", { name: "Precision drafts" }).click();
  await expect(item.getByRole("status")).toContainText(
    "No precision drafts available: This paragraph has no precision record.");
});

test("a long chapter loads in windows near the viewport", async ({ page }) => {
  const api = await openApp(page, {
    hash: "#/workbench/0",
    overrides: { [`/projects/${pid}/review/0`]: longChapter(0, 400) },
  });
  await ready(page);
  await expect(card(page, 1)).toContainText("Long paragraph 0");
  const windows = () => sent(api, "GET", `/projects/${pid}/chapters/0/window`)
    .map((request) => Number(new URL(request.path, "http://x").searchParams.get("offset")));
  expect(Math.max(...windows())).toBeLessThan(128);
  expect(await sheet(page).getByRole("listitem").count()).toBeLessThan(200);

  await sheet(page).locator(".rv-reader").evaluate((reader) => { reader.scrollTop = reader.scrollHeight; });
  await expect(card(page, 400)).toContainText("Long paragraph 399");
  await expect(sheet(page).getByText("End of chapter · 400 paragraphs")).toBeVisible();
  expect(windows()).toContain(384);
  // Jumping to the end skips the blocks in between.
  expect(windows()).not.toContain(192);
});

test("the review drawer lists issues and jumps to their paragraph", async ({ page }) => {
  await openApp(page, { hash: "#/workbench/1", overrides: { [`/projects/${pid}/review/runs`]: [reviewRun] } });
  await ready(page);
  const tools = sheet(page).getByRole("toolbar", { name: "Reading tools" });
  const opener = tools.getByRole("button", { name: "Review record" });
  await opener.click();
  const drawer = page.getByRole("dialog", { name: "Review record" });
  await expect(drawer).toContainText("Whole-book review · Review record");
  await expect(drawer).toContainText("Inconsistent rendering of the bell tower");

  await drawer.getByRole("button", { name: "Chapter 1 · Paragraph 3 · Go" }).click();
  await expect(page).toHaveURL(/#\/workbench\/0$/);
  await expect(card(page, 3)).toBeFocused();
  await expect(card(page, 3)).toContainText("Third paragraph");

  // The drawer stays open beside the reader for the next issue.
  await expect(drawer).toBeVisible();
  await drawer.getByRole("button", { name: "Close" }).click();
  await expect(drawer).toHaveCount(0);
  await opener.click();
  await expect(drawer).toBeVisible();
  // Escape dismisses the panel while focus is inside it, and focus goes back to its key.
  await drawer.getByRole("tab", { name: /^Issues/ }).focus();
  await page.keyboard.press("Escape");
  await expect(drawer).toHaveCount(0);
  await expect(opener).toBeFocused();
});
