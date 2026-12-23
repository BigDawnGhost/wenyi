import { expect, test, type Page } from "@playwright/test";
import { configuration, pid, project } from "../../../packages/ui/sandbox/fixtures";
import { openApp, ready, sent, sheet } from "../../../packages/ui/tests/e2e/app";

const actions = (page: Page) => sheet(page).getByRole("toolbar", { name: "Project settings actions" });
const configPath = `/projects/${pid}/config`;

test("workflow switches save the project configuration", async ({ page }) => {
  const api = await openApp(page, { hash: "#/config" });
  await ready(page);
  const save = actions(page).getByRole("button", { name: "Save settings" });
  await expect(save).toBeDisabled();
  const polish = sheet(page).getByRole("switch", { name: "Polishing" });
  await expect(polish).toBeChecked();
  await polish.click();
  await expect(sheet(page).getByText("Unsaved changes").first()).toBeVisible();
  await save.click();
  await expect(page.getByText("Project settings saved")).toBeVisible();
  const body = JSON.parse(sent(api, "PUT", configPath)[0].body!);
  expect(JSON.parse(body.yaml).pipeline.polish).toBe(false);
  await expect(save).toBeDisabled();
  await page.reload();
  await expect(sheet(page).getByRole("switch", { name: "Polishing" })).not.toBeChecked();
});

test("a rejected YAML document stays in the editor with the reason", async ({ page }) => {
  await openApp(page, { hash: "#/config" });
  await ready(page);
  await page.route(`**/api${configPath}`, (route) => route.request().method() === "PUT"
    ? route.fulfill({
      status: 422,
      json: { code: "invalid_configuration", message: "pipeline.polish must be a boolean", detail: "pipeline.polish must be a boolean" },
    })
    : route.fallback());
  await sheet(page).getByText("Advanced YAML").click();
  const yaml = sheet(page).getByRole("textbox", { name: "YAML configuration" });
  const draft = configuration.yaml.replace('"polish": true', '"polish": "sometimes"');
  await yaml.fill(draft);
  await expect(sheet(page).getByText("Edited, not saved")).toBeVisible();
  // The structured controls wait while the YAML draft is pending.
  await expect(sheet(page).getByRole("switch", { name: "Polishing" })).toBeDisabled();
  await actions(page).getByRole("button", { name: "Save settings" }).click();
  await expect(sheet(page).getByRole("alert").filter({ hasText: "The configuration is not valid." })).toBeVisible();
  await expect(yaml).toHaveValue(draft);

  await actions(page).getByRole("button", { name: "Discard changes" }).click();
  await expect(yaml).toHaveValue(configuration.yaml);
  await expect(sheet(page).getByRole("switch", { name: "Polishing" })).toBeEnabled();
});

test("the configuration is read-only while a task runs", async ({ page }) => {
  const running = { ...project, status: "translating" };
  await openApp(page, {
    hash: "#/config",
    overrides: { "/projects": [running], [`/projects/${pid}`]: running },
  });
  await ready(page);
  await expect(sheet(page).getByText(/^A task is running for this project, so its settings are read-only\./)).toBeVisible();
  await expect(sheet(page).getByRole("switch", { name: "Polishing" })).toBeDisabled();
  await expect(actions(page).getByRole("button", { name: "Save settings" })).toBeDisabled();
  await sheet(page).getByText("Advanced YAML").click();
  await expect(sheet(page).getByRole("textbox", { name: "YAML configuration" })).not.toBeEditable();
});

test("the model check reports the chosen workflow and links to global settings", async ({ page }) => {
  const api = await openApp(page, { hash: "#/config" });
  await ready(page);
  await actions(page).getByRole("button", { name: "Check model connectivity" }).click();
  await expect.poll(() => sent(api, "POST", `/projects/${pid}/models/check`).length).toBe(1);
  expect(JSON.parse(sent(api, "POST", `/projects/${pid}/models/check`)[0].body!)).toEqual({ workflow: "translate" });
  await expect(sheet(page).getByRole("status").filter({ hasText: /No connectivity results yet/ })).toHaveCount(0);

  await sheet(page).getByRole("button", { name: "Open global settings" }).click();
  await expect(page).toHaveURL(/#\/settings/);
});
