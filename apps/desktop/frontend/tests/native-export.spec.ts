import { expect, test, type Page } from "@playwright/test";
import { pid } from "../../../../packages/ui/sandbox/fixtures";
import { ready, sent, sheet } from "../../../../packages/ui/tests/e2e/app";
import { answerNative, nativeCalls, openDesktop } from "./desktop";

const form = (page: Page) => sheet(page).getByRole("region", { name: "New export" });
const history = (page: Page) => sheet(page).getByRole("region", { name: "Export history" });

test("dismissing the destination picker queues nothing", async ({ page }) => {
  const api = await openDesktop(page, { hash: "#/export" });
  await ready(page);
  await form(page).getByRole("button", { name: "DOCX" }).click();
  const generate = form(page).getByRole("button", { name: "Generate and save…" });
  await generate.click();
  await expect.poll(async () => (await nativeCalls(page, "native_export_save")).length).toBe(1);
  const [save] = await nativeCalls(page, "native_export_save");
  expect(save.args).toMatchObject({ projectId: pid, options: { format: "docx" } });
  expect(save.args).not.toHaveProperty("exportId");
  await expect(generate).toBeEnabled();
  // The native task owns the export: the page never queues one itself.
  expect(sent(api, "POST", `/projects/${pid}/exports`)).toEqual([]);
  await expect(page.getByText("Export queued", { exact: false })).toHaveCount(0);
  await expect(page.getByText(/^Saved to /)).toHaveCount(0);
  await expect(history(page)).toContainText("No exports yet");
});

test("a chosen destination is reported, and history entries save natively", async ({ page }) => {
  const api = await openDesktop(page, {
    hash: "#/export",
    overrides: {
      [`/projects/${pid}/exports`]: [{
        id: 2, project_id: pid, format: "epub", status: "done", options: { bilingual: false }, error: null,
        path: "/exports/book-1.epub", size: 4096, created_at: "2026-10-05T10:00:00Z",
      }],
    },
  });
  await ready(page);
  await answerNative(page, "native_export_save", { path: "/home/reader/Books/Test Book.epub" });
  await form(page).getByRole("button", { name: "Generate and save…" }).click();
  await expect(page.getByText("Saved to /home/reader/Books/Test Book.epub")).toBeVisible();

  await history(page).getByRole("button", { name: "Save book-1.epub as…" }).click();
  await expect.poll(async () => (await nativeCalls(page, "native_export_save")).length).toBe(2);
  const [, again] = await nativeCalls(page, "native_export_save");
  expect(again.args).toEqual({ projectId: pid, options: {}, exportId: 2 });
  expect(sent(api, "POST", `/projects/${pid}/exports`)).toEqual([]);
  expect(sent(api, "GET", `/projects/${pid}/exports/2/download`)).toEqual([]);
});
