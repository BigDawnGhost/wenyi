import { expect, test } from "@playwright/test";
import { fakeApi } from "../../../../packages/ui/sandbox/fixtures";
import { registerDesktopSetup } from "./shared-setup";

registerDesktopSetup();

// A compact work area, and the lowered minimum on a 1280 x 720 display at 150%.
for (const { width, height } of [{ width: 1072, height: 566 }, { width: 842, height: 422 }]) {
  test(`settings entry remains fully visible in a ${width} x ${height} desktop work area`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await fakeApi(page, { "/projects": [] });
    await page.goto("/");

    const settings = page.getByRole("link", { name: "Settings", exact: true });
    await expect(settings).toBeVisible();
    const bounds = await settings.boundingBox();
    expect(bounds).not.toBeNull();
    expect(bounds!.y).toBeGreaterThanOrEqual(0);
    expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(height);
  });
}
