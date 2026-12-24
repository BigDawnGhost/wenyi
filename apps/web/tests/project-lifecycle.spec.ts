import { expect, test, type Page } from "@playwright/test";
import { openApp, projectRow, ready, sent, sidebar } from "../../../packages/ui/tests/e2e/app";

const source = { name: "novel.epub", mimeType: "application/epub+zip", buffer: Buffer.from("PK epub fixture") };

async function openCreate(page: Page) {
  await sidebar(page).getByRole("button", { name: "Create project", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Create project" });
  await expect(dialog).toBeVisible();
  return dialog;
}

test("creating a project uploads the source and opens the new project", async ({ page }) => {
  const api = await openApp(page);
  await ready(page);
  const dialog = await openCreate(page);
  const submit = dialog.getByRole("button", { name: "Create project", exact: true });
  await dialog.getByLabel("Project name").fill("My Novel");
  await expect(submit).toBeDisabled();
  await dialog.getByLabel("Upload source").setInputFiles(source);
  await expect(dialog.getByText("novel.epub")).toBeVisible();
  await submit.click();

  await expect(dialog).toHaveCount(0);
  await ready(page, "My Novel");
  await expect(projectRow(page, "My Novel")).toHaveAttribute("aria-current", "true");
  const [upload] = sent(api, "POST", "/projects");
  expect(upload.body).toContain('"name":"My Novel"');
  expect(upload.body).toContain('filename="novel.epub"');
});

test("an oversized source keeps the form filled so it can be retried", async ({ page }) => {
  await openApp(page);
  await ready(page);
  await page.route("**/api/projects", (route) =>
    route.request().method() === "POST"
      ? route.fulfill({ status: 413, json: { code: "source_too_large", message: "Upload too large", detail: "Upload too large" } })
      : route.fallback());
  const dialog = await openCreate(page);
  await dialog.getByLabel("Project name").fill("Huge Book");
  await dialog.getByLabel("Upload source").setInputFiles(source);
  await dialog.getByRole("button", { name: "Create project", exact: true }).click();

  await expect(dialog.getByRole("alert")).toContainText("That file is larger than the 512 MiB upload limit.");
  await expect(dialog.getByLabel("Project name")).toHaveValue("Huge Book");
  await expect(dialog.getByText("novel.epub")).toBeVisible();

  await page.unroute("**/api/projects");
  await dialog.getByRole("button", { name: "Create project", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await ready(page, "Huge Book");
});

test("deleting a project confirms, survives a failure and returns focus to the sidebar", async ({ page }) => {
  await openApp(page);
  await ready(page);
  let failures = 1;
  await page.route("**/api/projects/book-3", (route) => {
    if (route.request().method() !== "DELETE" || failures-- <= 0) return route.fallback();
    return route.fulfill({ status: 500, json: { message: "Disk is locked", detail: "Disk is locked" } });
  });
  await sidebar(page).getByRole("button", { name: "Actions for 短篇样例" }).click();
  await page.getByRole("menuitem", { name: "Delete" }).click();
  const dialog = page.getByRole("dialog", { name: "Delete project" });
  await expect(dialog).toContainText("短篇样例");
  await expect(dialog.getByRole("button", { name: "Cancel" })).toBeFocused();

  await dialog.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(dialog.getByRole("alert")).toContainText("Disk is locked");
  await expect(projectRow(page, "短篇样例")).toBeVisible();

  await dialog.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(dialog.getByRole("status")).toHaveText("Project “短篇样例” deleted");
  const done = dialog.getByRole("button", { name: "Done" });
  await expect(done).toBeFocused();
  await done.click();
  await expect(dialog).toHaveCount(0);
  await expect(projectRow(page, "短篇样例")).toHaveCount(0);
  await expect(projectRow(page, "Test Book")).toBeFocused();
});

test("a project with an active run cannot be deleted", async ({ page }) => {
  await openApp(page);
  await ready(page);
  await sidebar(page).getByRole("button", { name: "Actions for 雾谷试译" }).click();
  await page.getByRole("menuitem", { name: "Delete" }).click();
  const dialog = page.getByRole("dialog", { name: "Delete project" });
  await expect(dialog.getByRole("status")).toHaveText(
    "A task is running. Pause it or wait until it finishes before deleting the project.");
  await expect(dialog.getByRole("button", { name: "Delete", exact: true })).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(sidebar(page).getByRole("button", { name: "Actions for 雾谷试译" })).toBeFocused();
});
