import { expect, test, type Page } from "@playwright/test";
import { configuration, pid, project } from "../../../packages/ui/sandbox/fixtures";
import { openApp, ready, sent, sheet, viewTab } from "../../../packages/ui/tests/e2e/app";

const actions = (page: Page) => sheet(page).getByRole("toolbar", { name: "Project settings actions" });
const configPath = `/projects/${pid}/config`;

test("workflow switches save as soon as they change", async ({ page }) => {
  const api = await openApp(page, { hash: "#/config" });
  await ready(page);
  const polish = sheet(page).getByRole("switch", { name: "Polishing" });
  await expect(polish).toBeChecked();
  await polish.click();
  await expect(page.getByText("Project settings saved")).toBeVisible();
  const body = JSON.parse(sent(api, "PUT", configPath)[0].body!);
  expect(JSON.parse(body.yaml).pipeline.polish).toBe(false);
  await expect(polish).toBeFocused();
  await expect(actions(page).getByRole("button")).toHaveCount(1);
  await page.reload();
  await expect(sheet(page).getByRole("switch", { name: "Polishing" })).not.toBeChecked();
});

test("a rejected YAML document stays in the editor with the reason, even after leaving", async ({ page }) => {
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
  // The structured controls wait while the YAML is not saved.
  await expect(sheet(page).getByRole("switch", { name: "Polishing" })).toBeDisabled();
  await yaml.blur();
  const refused = sheet(page).getByRole("alert").filter({ hasText: "The configuration is not valid." });
  await expect(refused).toContainText("pipeline.polish must be a boolean");
  await expect(yaml).toHaveValue(draft);

  await viewTab(page, "Overview").click();
  await viewTab(page, "Config").click();
  await expect(refused).toBeVisible();
  await expect(yaml).toHaveValue(draft);
  await refused.getByRole("button", { name: "Discard my edit" }).click();
  await expect(yaml).toHaveValue(configuration.yaml);
  await expect(yaml).toBeFocused();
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
  await sheet(page).getByText("Advanced YAML").click();
  await expect(sheet(page).getByRole("textbox", { name: "YAML configuration" })).not.toBeEditable();
});

test("the model check reports the chosen workflow and links to global settings", async ({ page }) => {
  const api = await openApp(page, { hash: "#/config" });
  await ready(page);
  await actions(page).getByRole("button", { name: "Check model connectivity" }).click();
  await expect.poll(() => sent(api, "POST", `/projects/${pid}/models/check`).length).toBe(1);
  expect(JSON.parse(sent(api, "POST", `/projects/${pid}/models/check`)[0].body!)).toEqual({ workflow: "translate" });
  await expect(sheet(page).getByRole("status").filter({ hasText: /Not checked yet/ })).toHaveCount(0);

  await sheet(page).getByRole("button", { name: "Open global settings" }).click();
  await expect(page).toHaveURL(/#\/settings/);
});
