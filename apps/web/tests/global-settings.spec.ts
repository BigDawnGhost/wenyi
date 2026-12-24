import { expect, test, type Page } from "@playwright/test";
import { effective, globalConfiguration } from "../../../packages/ui/sandbox/fixtures";
import { openApp, sent, sheet } from "../../../packages/ui/tests/e2e/app";

const sections = (page: Page) => page.getByRole("navigation", { name: "Settings navigation" });
const open = async (page: Page, section: string) => {
  await sections(page).getByRole("link", { name: section, exact: true }).click();
  await expect(sheet(page).getByRole("heading", { level: 1, name: section })).toBeVisible();
};
const saved = (api: Awaited<ReturnType<typeof openApp>>) =>
  sent(api, "PUT", "/settings").map((request) => JSON.parse(request.body!) as { yaml: string; revision: number });

test("a setting saves as soon as it changes, each on the revision before", async ({ page }) => {
  const api = await openApp(page, { hash: "#/settings/workflow" });
  const polish = sheet(page).getByRole("switch", { name: "Polish" });
  await polish.click();
  await expect(page.getByText("Global settings saved")).toBeVisible();
  await expect(polish).toBeFocused();
  // Leaving right after a change does not lose it.
  await open(page, "General");
  await sheet(page).getByRole("switch", { name: "Add an EPUB “About this translation” page" }).click();
  await page.getByRole("button", { name: "Back", exact: true }).click();
  await expect.poll(() => saved(api).map((body) => body.revision)).toEqual([0, 1]);
  const document = JSON.parse(saved(api)[1].yaml);
  expect(document.pipeline.polish).toBe(false);
  expect(document.output.about_page).toBe(false);
  await page.goto("/#/settings/workflow");
  await page.reload();
  await expect(polish).not.toBeChecked();
});

test("a change is laid over settings another window saved meanwhile", async ({ page }) => {
  const api = await openApp(page, { hash: "#/settings/workflow" });
  await expect(sheet(page).getByRole("switch", { name: "Polish" })).toBeEnabled();
  // Another window saved first: book understanding is now off at revision 1.
  const newer = { ...effective, pipeline: { ...effective.pipeline, book_understanding: false } };
  api.state.writes["/settings"] = { ...globalConfiguration, revision: 1, effective: newer, yaml: JSON.stringify(newer, null, 2) };

  await sheet(page).getByRole("switch", { name: "Polish" }).click();
  await expect(sheet(page).getByRole("switch", { name: "Book understanding" })).not.toBeChecked();
  await expect(sheet(page).getByRole("switch", { name: "Polish" })).not.toBeChecked();
  await expect.poll(() => saved(api).map((attempt) => attempt.revision)).toEqual([0, 1]);
  expect(JSON.parse(saved(api)[1].yaml).pipeline).toMatchObject({ polish: false, book_understanding: false });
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

test("the advanced YAML saves on leaving the field and holds the other sections when refused", async ({ page }) => {
  const api = await openApp(page, { hash: "#/settings/advanced" });
  const yaml = sheet(page).getByRole("textbox", { name: "Global YAML configuration" });
  await yaml.fill("pipeline: [");
  await open(page, "Workflow");
  const polish = sheet(page).getByRole("switch", { name: "Polish" });
  await expect(sheet(page).getByText("The YAML in Advanced has changes that could not be saved.")).toBeVisible();
  await expect(polish).toBeDisabled();
  await sheet(page).getByRole("link", { name: "Open Advanced" }).click();
  await expect(page).toHaveURL(/#\/settings\/advanced$/);
  await expect(yaml).toHaveValue("pipeline: [");
  await expect(sheet(page).getByRole("alert").filter({ hasText: "Not saved" })).toBeVisible();

  const edited = JSON.stringify({ ...effective, pipeline: { ...effective.pipeline, review: false } }, null, 2);
  await yaml.fill(edited);
  await open(page, "Workflow");
  await expect(sheet(page).getByRole("switch", { name: "Whole-book review" })).not.toBeChecked();
  await expect(polish).toBeEnabled();
  expect(saved(api).at(-1)!.yaml).toBe(edited);
});
