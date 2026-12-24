import { expect, test, type Page } from "@playwright/test";
import { choose, sent, sheet } from "../../../../packages/ui/tests/e2e/app";
import { desktopFixtures, nativeCalls, openDesktop, origin } from "./desktop";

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

test("A provider key is replaced with Enter and focus stays on its row", async ({ page }) => {
  const api = await openDesktop(page, {
    hash: "#/settings/providers",
    overrides: {
      "/settings/models/list": { ok: true, category: null, models: ["deepseek-flash"] },
      "/desktop/credentials/deepseek": (desktopFixtures["/desktop/credentials"] as Record<string, unknown>).deepseek,
    },
  });
  const deepseek = section(page, "Models & connections").getByRole("group", { name: "DeepSeek" });
  const toggle = deepseek.getByRole("button", { name: /Configured/ });
  const replace = deepseek.getByRole("button", { name: "Replace key" });
  await toggle.click();
  await replace.click();
  await page.keyboard.press("Escape");
  await expect(replace).toBeFocused();

  await replace.click();
  await page.keyboard.type("fixture-key");
  expect(sent(api, "PUT", "/desktop/credentials")).toEqual([]);
  await page.keyboard.press("Enter");
  await expect(toggle).toBeFocused();
  await expect(deepseek.getByRole("textbox")).toHaveCount(0);
  expect(sent(api, "PUT", "/desktop/credentials/deepseek").map((request) => JSON.parse(request.body!)))
    .toEqual([{ mode: "manual", secret: "fixture-key" }]);
});

const mineruPath = "/desktop/external-credentials/mineru";
const savedKey = { ...(desktopFixtures[mineruPath] as object), storage: "system", available: true };

/** Answer MinerU key writes like the credential store and record them. */
async function mineruWrites(page: Page, fail = 0) {
  const writes: unknown[] = [];
  await page.route(`${origin}${mineruPath}`, async (route) => {
    if (route.request().method() !== "PUT") return route.fallback();
    const body = route.request().postDataJSON() as { clear?: boolean };
    writes.push(body);
    if (writes.length <= fail) return route.fulfill({ status: 503, json: { detail: "vault locked" } });
    return route.fulfill({ json: body.clear ? desktopFixtures[mineruPath] : savedKey });
  });
  return writes;
}

test("The MinerU key is saved with Enter only, and a failed save can be sent again", async ({ page }) => {
  await openDesktop(page, { hash: "#/settings/pdf" });
  const writes = await mineruWrites(page, 1);
  const pdf = section(page, "PDF");
  const field = pdf.getByRole("textbox", { name: "MinerU API key" });
  await field.fill("fixture-key");
  // Leaving the field keeps the draft and writes nothing.
  await field.blur();
  await field.focus();
  await page.keyboard.press("Enter");
  await expect(pdf.getByRole("alert")).toHaveText("The key could not be saved. Press Enter to try again.");
  await expect(field).toHaveValue("fixture-key");
  await expect(field).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(pdf.getByText("Configured", { exact: true })).toBeVisible();
  await expect(field).toHaveCount(0);
  await expect(pdf.getByRole("button", { name: "Replace key" })).toBeFocused();
  expect(writes).toEqual([{ secret: "fixture-key" }, { secret: "fixture-key" }]);
});

test("A stored MinerU key can be replaced or removed without being shown", async ({ page }) => {
  const api = await openDesktop(page, { hash: "#/settings/pdf", overrides: { [mineruPath]: savedKey } });
  const writes = await mineruWrites(page);
  const pdf = section(page, "PDF");
  const replace = pdf.getByRole("button", { name: "Replace key" });
  const field = pdf.getByRole("textbox", { name: "MinerU API key" });
  await replace.click();
  await expect(field).toBeFocused();
  await expect(field).toHaveValue("");
  await page.keyboard.press("Escape");
  await expect(field).toHaveCount(0);
  await expect(replace).toBeFocused();
  expect(writes).toEqual([]);

  await replace.click();
  await pdf.getByRole("button", { name: "Remove key" }).click();
  await expect(pdf.getByRole("button", { name: "Remove key" })).toHaveCount(0);
  await expect(field).toBeFocused();
  expect(writes).toEqual([{ clear: true }]);
  expect(sent(api, "GET", `${mineruPath}/secret`)).toEqual([]);
});

test("A MinerU key from the environment is named and cannot be edited here", async ({ page }) => {
  await openDesktop(page, {
    hash: "#/settings/pdf",
    overrides: { [mineruPath]: { ...savedKey, mode: "environment", storage: null } },
  });
  const pdf = section(page, "PDF");
  await expect(pdf.getByText("Uses the environment variable MINERU_API_KEY.")).toBeVisible();
  await expect(pdf.getByText("Configured", { exact: true })).toBeVisible();
  await expect(pdf.getByRole("textbox")).toHaveCount(0);
  await expect(pdf.getByRole("button", { name: "Replace key" })).toHaveCount(0);
});

test("The BabelDOC plugin is its own card with its licence", async ({ page }) => {
  await openDesktop(page, { hash: "#/settings/pdf" });
  // The plugin keeps its separate licence beside its name.
  const plugin = section(page, "BabelDOC plugin AGPL-3.0-only");
  await expect(plugin.getByRole("heading", { level: 2, name: "BabelDOC plugin AGPL-3.0-only" })).toBeVisible();
  await expect(plugin.getByRole("status").filter({ hasText: "Disabled" })).toBeVisible();
  await expect(plugin.getByRole("button", { name: "Enable and download" })).toBeEnabled();
});

test("Diagnostics and About open as their own sections", async ({ page }) => {
  await openDesktop(page, { hash: "#/settings", native: { desktop_diagnostics_detail: null } });
  await openSection(page, "Diagnostics and feedback");
  const diagnostics = section(page, "Diagnostics and feedback");
  await expect(diagnostics).toContainText("/tmp/wenyi-fixture/logs");
  await expect(diagnostics).toContainText("2.0 MiB of 200 MiB used");
  await expect(diagnostics.getByRole("button", { name: "Export diagnostic report" })).toBeEnabled();
  await diagnostics.getByRole("switch", { name: "Detailed logging" }).click();
  await expect.poll(() => nativeCalls(page, "desktop_diagnostics_detail"))
    .toEqual([{ command: "desktop_diagnostics_detail", args: { enabled: true } }]);

  await openSection(page, "About");
  const updates = section(page, "Desktop updates");
  await expect(updates).toContainText("Current version: 0.9.0");
  await expect(updates.getByRole("button", { name: "Check for updates" })).toBeEnabled();
  await expect(page).toHaveURL(/#\/settings\/updates$/);
});

test("A key that is typed but not saved holds back installing an update", async ({ page }) => {
  await openDesktop(page, {
    hash: "#/settings/pdf",
    native: { desktop_update_status: { currentVersion: "0.9.0", mode: "automatic", phase: "ready", version: "1.0.0", downloaded: 1 } },
  });
  const field = section(page, "PDF").getByRole("textbox", { name: "MinerU API key" });
  await field.fill("fixture-key");
  await openSection(page, "About");
  const updates = section(page, "Desktop updates");
  const install = updates.getByRole("button", { name: "Install and restart" });
  await expect(updates).toContainText("Save or discard configuration and credential edits");
  await expect(install).toBeDisabled();

  await openSection(page, "PDF");
  await field.fill("");
  await openSection(page, "About");
  await expect(install).toBeEnabled();
  await expect(updates).not.toContainText("Save or discard configuration and credential edits");
});
