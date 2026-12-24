import { expect, test } from "@playwright/test";
import { ready } from "../../../../packages/ui/tests/e2e/app";
import { answerNative, nativeCalls, openDesktop } from "./desktop";

const commands = async (page: Parameters<typeof nativeCalls>[0]) =>
  (await nativeCalls(page)).map((call) => call.command).filter((command) => command.startsWith("plugin:window|"));

test("a frameless window draws the titlebar keys and drives the native window", async ({ page }) => {
  await openDesktop(page, { frame: "frameless" });
  await ready(page);
  const keys = page.getByRole("group", { name: "Window controls" });
  await expect(keys.getByRole("button")).toHaveCount(3);
  await expect(keys.getByRole("button", { name: "Minimize" })).toBeVisible();
  await expect(keys.getByRole("button", { name: "Maximize" })).toBeVisible();
  await expect(keys.getByRole("button", { name: "Close" })).toBeVisible();
  // The titlebar subscribes to resizes, so maximizing elsewhere (double-click, snap) updates the key.
  await expect.poll(async () => (await nativeCalls(page, "plugin:event|listen")).length).toBeGreaterThan(0);
  const [listen] = await nativeCalls(page, "plugin:event|listen");
  expect(listen.args).toMatchObject({ event: "tauri://resize", target: { kind: "Window", label: "main" } });

  await keys.getByRole("button", { name: "Minimize" }).click();
  await expect.poll(() => commands(page)).toContain("plugin:window|minimize");

  await answerNative(page, "plugin:window|is_maximized", true);
  await keys.getByRole("button", { name: "Maximize" }).click();
  await expect(keys.getByRole("button", { name: "Restore down" })).toBeVisible();
  expect(await commands(page)).toContain("plugin:window|toggle_maximize");

  await keys.getByRole("button", { name: "Close" }).click();
  await expect.poll(() => commands(page)).toContain("plugin:window|close");
  // The theme keeps the native backdrop in step with the page.
  const backdrops = await nativeCalls(page, "plugin:window|set_background_color");
  expect(backdrops.length).toBeGreaterThan(0);
  expect(backdrops.at(-1)!.args).toEqual({ value: expect.stringMatching(/^#[0-9a-f]{6}$/) });
});

test("a native frame keeps the system titlebar and draws no keys", async ({ page }) => {
  await openDesktop(page, { frame: "native" });
  await ready(page);
  await expect(page.getByRole("group", { name: "Window controls" })).toHaveCount(0);
  expect(await commands(page)).toEqual([]);
});
