import { expect, test, type Page } from "@playwright/test";
import { pid, project } from "../../../packages/ui/sandbox/fixtures";
import { openApp, ready, sent, sheet } from "../../../packages/ui/tests/e2e/app";

const form = (page: Page) => sheet(page).getByRole("region", { name: "New export" });
const history = (page: Page) => sheet(page).getByRole("region", { name: "Export history" });

test("an export is queued, polled until done and downloaded", async ({ page }) => {
  const api = await openApp(page, { hash: "#/export" });
  await ready(page);
  await expect(history(page)).toContainText("No exports yet");
  await expect(form(page).getByRole("button", { name: "PDF" })).toBeDisabled();

  await form(page).getByRole("button", { name: "DOCX" }).click();
  await expect(form(page).getByRole("button", { name: "DOCX" })).toHaveAttribute("aria-pressed", "true");
  await form(page).getByRole("radio", { name: /^Bilingual/ }).check();
  await form(page).getByRole("button", { name: "Generate export" }).click();
  await expect(page.getByText("Export queued; it appears in the history when ready.")).toBeVisible();
  expect(JSON.parse(sent(api, "POST", `/projects/${pid}/exports`)[0].body!)).toMatchObject({ format: "docx", bilingual: true });

  const record = history(page).getByRole("listitem").first();
  const download = record.getByRole("button", { name: "Download book-1-1.docx" });
  // The history polls while the export is in flight; the key unlocks once it is done.
  await expect(record).toContainText("Done", { timeout: 10_000 });
  await expect(record).toContainText("Bilingual");
  await expect(history(page)).toContainText("1 files");
  await expect(download).toBeEnabled();

  await page.route(`**/api/projects/${pid}/exports/1/download`, (route) => route.fulfill({
    body: "docx bytes",
    headers: { "content-type": "application/octet-stream", "content-disposition": 'attachment; filename="book-1-1.docx"' },
  }));
  const file = page.waitForEvent("download");
  await download.click();
  expect((await file).suggestedFilename()).toBe("book-1-1.docx");
});

test("the history lists earlier exports, and a running task does not block exporting", async ({ page }) => {
  const running = { ...project, status: "translating" };
  await openApp(page, {
    hash: "#/export",
    overrides: {
      "/projects": [running],
      [`/projects/${pid}`]: running,
      [`/projects/${pid}/exports`]: [
        {
          id: 3, project_id: pid, format: "epub", status: "failed", options: {}, error: "Writer crashed",
          path: null, size: null, created_at: "2026-10-05T11:00:00Z",
        },
        {
          id: 2, project_id: pid, format: "epub", status: "done", options: { bilingual: false }, error: null,
          path: "/exports/book-1.epub", size: 4096, created_at: "2026-10-05T10:00:00Z",
        },
      ],
    },
  });
  await ready(page);
  await expect(form(page)).toBeVisible();
  await expect(sheet(page).getByText("A task is running; the export uses the translation saved so far.")).toBeVisible();
  await expect(form(page).getByRole("button", { name: "Generate export" })).toBeEnabled();

  const rows = history(page).getByRole("listitem");
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0)).toContainText("Failed");
  await expect(rows.nth(0)).toContainText("Writer crashed");
  await expect(rows.nth(0).getByRole("button")).toBeDisabled();
  await expect(rows.nth(1)).toContainText("book-1.epub");
  await expect(rows.nth(1)).toContainText("4.0 KB");
  await expect(rows.nth(1).getByRole("button", { name: "Download book-1.epub" })).toBeEnabled();
});

test("export waits for a parsed source", async ({ page }) => {
  const unparsed = { ...project, status: "parsing", initialized: false, output_formats: [] };
  await openApp(page, {
    hash: "#/export",
    overrides: { "/projects": [unparsed], [`/projects/${pid}`]: unparsed },
  });
  await ready(page);
  await expect(sheet(page).getByText("Export becomes available once the source has been parsed.")).toBeVisible();
});
