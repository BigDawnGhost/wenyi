import { expect, test, type Page } from "@playwright/test";
import { effective, globalConfiguration } from "../../../packages/ui/sandbox/fixtures";
import { openApp, sent, sheet } from "../../../packages/ui/tests/e2e/app";

const sections = (page: Page) => page.getByRole("navigation", { name: "Settings navigation" });
const saveBar = (page: Page) => sheet(page).getByRole("region", { name: "Unsaved changes" });
const open = async (page: Page, section: string) => {
  await sections(page).getByRole("link", { name: section, exact: true }).click();
  await expect(sheet(page).getByRole("heading", { level: 1, name: section })).toBeVisible();
};
const saved = (api: Awaited<ReturnType<typeof openApp>>) =>
  sent(api, "PUT", "/settings").map((request) => JSON.parse(request.body!) as { yaml: string; revision: number });

test("the save bar collects edits from every section and saves them together", async ({ page }) => {
  const api = await openApp(page, { hash: "#/settings/workflow" });
  await expect(sheet(page).getByRole("heading", { level: 1, name: "Workflow" })).toBeVisible();
  await expect(saveBar(page)).toHaveCount(0);
  await sheet(page).getByRole("switch", { name: "Polish" }).click();
  await expect(saveBar(page)).toContainText("1 unsaved changes");

  await open(page, "General");
  await sheet(page).getByRole("switch", { name: "Add an EPUB “About this translation” page" }).click();
  await expect(saveBar(page)).toContainText("2 unsaved changes");
  // Unsaved edits survive switching sections.
  await open(page, "Workflow");
  await expect(sheet(page).getByRole("switch", { name: "Polish" })).not.toBeChecked();

  await saveBar(page).getByRole("button", { name: "Save settings" }).click();
  await expect(saveBar(page)).toHaveCount(0);
  const [body] = saved(api);
  expect(body.revision).toBe(0);
  const document = JSON.parse(body.yaml);
  expect(document.pipeline.polish).toBe(false);
  expect(document.output.about_page).toBe(false);
  await page.reload();
  await expect(sheet(page).getByRole("switch", { name: "Polish" })).not.toBeChecked();
});

test("a settings conflict reloads the latest settings and keeps the edits on top", async ({ page }) => {
  const api = await openApp(page, { hash: "#/settings/workflow" });
  await sheet(page).getByRole("switch", { name: "Polish" }).click();
  // Another window saved first: book understanding is now off at revision 1.
  const newer = { ...effective, pipeline: { ...effective.pipeline, book_understanding: false } };
  api.state.writes["/settings"] = { ...globalConfiguration, revision: 1, effective: newer, yaml: JSON.stringify(newer, null, 2) };

  await saveBar(page).getByRole("button", { name: "Save settings" }).click();
  await expect(sheet(page).getByText(
    "These settings were changed elsewhere and have been reloaded. Your edits are kept; review them and save again.",
  )).toBeVisible();
  await expect(sheet(page).getByRole("switch", { name: "Book understanding" })).not.toBeChecked();
  await expect(sheet(page).getByRole("switch", { name: "Polish" })).not.toBeChecked();

  await saveBar(page).getByRole("button", { name: "Save settings" }).click();
  await expect(saveBar(page)).toHaveCount(0);
  const attempts = saved(api);
  expect(attempts.map((attempt) => attempt.revision)).toEqual([0, 1]);
  const document = JSON.parse(attempts[1].yaml);
  expect(document.pipeline).toMatchObject({ polish: false, book_understanding: false });
});

test("Web connections name the environment variable that holds each key", async ({ page }) => {
  const withEnv = {
    ...effective,
    llm: { ...effective.llm, providers: { deepseek: { kind: "deepseek", api_key_env: "DEEPSEEK_WORK_KEY" } } },
  };
  await openApp(page, {
    hash: "#/settings/providers",
    overrides: { "/settings": { ...globalConfiguration, effective: withEnv, yaml: JSON.stringify(withEnv, null, 2) } },
  });
  const card = sheet(page).getByRole("region", { name: "Models & connections" });
  await expect(card).toContainText("API keys come from server environment variables");
  const connection = card.getByRole("list", { name: "API connections" }).getByRole("listitem");
  await expect(connection).toContainText("DEEPSEEK_WORK_KEY");
  await expect(card.getByLabel("API key", { exact: true })).toHaveCount(0);

  const edit = card.getByRole("button", { name: "Edit API connection deepseek" });
  await edit.click();
  const dialog = page.getByRole("dialog", { name: "Edit API connection deepseek" });
  await expect(dialog.getByLabel("API key environment variable")).toHaveValue("DEEPSEEK_WORK_KEY");
  await expect(dialog.locator('input[type="password"]')).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(edit).toBeFocused();
});

test("the advanced YAML saves on its own and holds the other sections", async ({ page }) => {
  const api = await openApp(page, { hash: "#/settings/advanced" });
  const yaml = sheet(page).getByRole("textbox", { name: "Global YAML configuration" });
  const edited = JSON.stringify({ ...effective, pipeline: { ...effective.pipeline, review: false } }, null, 2);
  await yaml.fill(edited);

  await open(page, "Workflow");
  await expect(sheet(page).getByText("Save or discard your YAML changes in Advanced before changing these settings.")).toBeVisible();
  await expect(sheet(page).getByRole("switch", { name: "Polish" })).toBeDisabled();
  await sheet(page).getByRole("link", { name: /YAML/ }).click();
  await expect(page).toHaveURL(/#\/settings\/advanced$/);
  await expect(yaml).toHaveValue(edited);

  // The YAML has its own keys; the shared save bar is for the structured cards.
  await expect(saveBar(page)).toHaveCount(0);
  const advanced = sheet(page).getByRole("region", { name: "Advanced" });
  await advanced.getByRole("button", { name: "Save settings" }).click();
  await expect(advanced.getByRole("button", { name: "Save settings" })).toBeDisabled();
  expect(saved(api)[0].yaml).toBe(edited);
  await open(page, "Workflow");
  await expect(sheet(page).getByRole("switch", { name: "Whole-book review" })).not.toBeChecked();
  await expect(sheet(page).getByRole("switch", { name: "Polish" })).toBeEnabled();
});
