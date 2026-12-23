import { expect, test, type Page } from "@playwright/test";
import { choose, sent, sheet } from "../../../../packages/ui/tests/e2e/app";
import { nativeCalls, openDesktop } from "./desktop";

const sections = (page: Page) => page.getByRole("navigation", { name: "Settings navigation" });
const section = (page: Page, name: string) => sheet(page).getByRole("region", { name, exact: true });

async function openSection(page: Page, link: string, heading = link) {
  await sections(page).getByRole("link", { name: link, exact: true }).click();
  await expect(sheet(page).getByRole("heading", { level: 1, name: heading })).toBeVisible();
}

test("Desktop adds its own sections to the settings sidebar", async ({ page }) => {
  await openDesktop(page, { hash: "#/settings" });
  await expect(sections(page).getByRole("link")).toHaveText([
    "General", "Models & connections", "Stage models", "Workflow", "PDF", "Advanced",
    "Diagnostics and feedback", "About",
  ]);
  await expect(sections(page).getByRole("link", { name: "General" })).toHaveAttribute("aria-current", "page");
});

test("General carries the interface zoom and notification rows", async ({ page }) => {
  await openDesktop(page, { hash: "#/settings/general" });
  const general = section(page, "General");
  await expect(general.getByText("Interface zoom", { exact: true })).toBeVisible();
  await expect(general.getByRole("combobox", { name: "Interface zoom" })).toHaveText("100%");
  await choose(general, "Interface zoom", "110%");
  await expect(general.getByRole("combobox", { name: "Interface zoom" })).toHaveText("110%");
  expect(await nativeCalls(page, "desktop_interface_zoom")).toContainEqual({ command: "desktop_interface_zoom", args: { percent: 110 } });

  const notifications = general.getByRole("switch", { name: "Status notifications" });
  await expect(notifications).toBeChecked();
  await notifications.click();
  await expect(notifications).not.toBeChecked();
  expect(await nativeCalls(page, "desktop_notifications_set_enabled")).toEqual([
    { command: "desktop_notifications_set_enabled", args: { enabled: false } },
  ]);
});

test("Models & connections lists the credential rows the host keeps", async ({ page }) => {
  const api = await openDesktop(page, { hash: "#/settings/providers" });
  const providers = section(page, "Models & connections");
  // Keys live in the Desktop credential store, not in server environment variables.
  await expect(providers.getByText("API keys come from server environment variables")).toHaveCount(0);
  const deepseek = providers.getByRole("group", { name: "DeepSeek" });
  await expect(deepseek).toContainText("Configured");
  const openai = providers.getByRole("group", { name: "OpenAI" });
  await expect(openai.getByRole("textbox", { name: "OpenAI API key" })).toBeVisible();
  expect(sent(api, "GET", "/desktop/credentials").length).toBeGreaterThan(0);
  // Secrets are read only when someone asks for them.
  expect(api.requests.some((request) => request.path.endsWith("/secret"))).toBe(false);
});

test("PDF carries the MinerU key and the BabelDOC plugin with its licence", async ({ page }) => {
  await openDesktop(page, { hash: "#/settings/pdf" });
  const pdf = section(page, "PDF");
  await expect(pdf.getByRole("textbox", { name: "MinerU API key" })).toBeVisible();
  // The plugin keeps its separate licence beside its name.
  await expect(pdf.getByRole("heading", { level: 3, name: "BabelDOC plugin AGPL-3.0-only" })).toBeVisible();
  await expect(pdf.getByRole("status").filter({ hasText: "Disabled" })).toBeVisible();
  await expect(pdf.getByRole("button", { name: "Enable and download" })).toBeEnabled();
});

test("Diagnostics and About open as their own sections", async ({ page }) => {
  await openDesktop(page, { hash: "#/settings" });
  await openSection(page, "Diagnostics and feedback");
  const diagnostics = section(page, "Diagnostics and feedback");
  await expect(diagnostics).toContainText("Log folder: /tmp/wenyi-fixture/logs");
  await expect(diagnostics).toContainText("Stored: 2.0 MiB");
  expect((await nativeCalls(page)).some((call) => call.command === "desktop_diagnostics_status")).toBe(true);

  await openSection(page, "About");
  const updates = section(page, "Desktop updates");
  await expect(updates).toContainText("Current version: 0.9.0");
  await expect(updates.getByRole("button", { name: "Check for updates" })).toBeEnabled();
  await expect(page).toHaveURL(/#\/settings\/updates$/);
});
