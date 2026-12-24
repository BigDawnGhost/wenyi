import { expect, test } from "@playwright/test";
import { pid } from "../../../../packages/ui/sandbox/fixtures";
import { projectRow, ready, sheet } from "../../../../packages/ui/tests/e2e/app";
import { installHost, openDesktop, origin, token } from "./desktop";

test("without the native bootstrap Desktop waits and never acts as a browser app", async ({ page }) => {
  const fetches: string[] = [];
  page.on("request", (request) => {
    if (request.resourceType() === "fetch") fetches.push(request.url());
  });
  await installHost(page, { pending: true });
  await page.goto("/");
  const placeholder = page.locator('[data-runtime-state="pending"]');
  await expect(placeholder).toBeVisible();
  await expect(page.getByRole("status", { name: "Starting local service…" })).toBeVisible();
  await expect(page.getByRole("complementary")).toHaveCount(0);
  await page.waitForTimeout(300);
  expect(fetches).toEqual([]);
});

test("the ready event mounts the shell and requests carry the bootstrap token", async ({ page }) => {
  const authorizations = new Set<string>();
  page.on("request", (request) => {
    if (request.url().startsWith(origin)) authorizations.add(request.headers()["authorization"] ?? "");
  });
  await openDesktop(page, { pending: true });
  await expect(page.locator('[data-runtime-state="pending"]')).toBeVisible();
  await page.evaluate(({ origin, token }) => {
    window.__WENYI_DESKTOP__ = { apiBase: origin, token };
    window.dispatchEvent(new Event("wenyi:desktop-ready"));
  }, { origin, token });
  await ready(page);
  await expect(projectRow(page, "Test Book")).toHaveAttribute("aria-current", "true");
  expect([...authorizations]).toEqual([`Bearer ${token}`]);
});

test("a failed local service shows a final error with reload", async ({ page }) => {
  await openDesktop(page, { pending: true });
  await page.evaluate(() => {
    window.dispatchEvent(new CustomEvent("wenyi:desktop-error", { detail: "Port 19481 is in use." }));
  });
  const failure = page.getByRole("alert");
  await expect(failure.getByRole("heading", { name: "Local service unavailable" })).toBeVisible();
  await expect(failure).toContainText("Port 19481 is in use.");
  await expect(failure.getByRole("button", { name: "Reload" })).toBeVisible();
});

test("the shared shell runs over the Desktop transport", async ({ page }) => {
  const api = await openDesktop(page, { hash: "#/workbench/0" });
  await ready(page);
  await expect(sheet(page).getByRole("heading", { level: 2, name: "Chapter One: Departure" })).toBeVisible();
  expect(api.requests.some((request) => request.path === `/projects/${pid}`)).toBe(true);
  // The Web host's /api prefix never appears on the Desktop transport.
  expect(api.requests.every((request) => !request.path.startsWith("/api/"))).toBe(true);
});
