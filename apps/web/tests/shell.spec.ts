import { expect, test } from "@playwright/test";
import { choose, openApp, projectRow, ready, sheet, sidebar, viewTab, viewTabs } from "../../../packages/ui/tests/e2e/app";

test("the sidebar selection survives a reload and drives the sheet", async ({ page }) => {
  await openApp(page);
  await ready(page);
  await expect(projectRow(page, "Test Book")).toHaveAttribute("aria-current", "true");
  await expect(page).toHaveTitle("Project overview · Test Book — Wenyi");

  await projectRow(page, "短篇样例").click();
  await ready(page, "短篇样例");
  await expect(sheet(page).getByText("EN → ZH", { exact: true })).toBeVisible();
  await expect(projectRow(page, "Test Book")).not.toHaveAttribute("aria-current");
  await page.reload();
  await ready(page, "短篇样例");
  await expect(projectRow(page, "短篇样例")).toHaveAttribute("aria-current", "true");
});

test("six view tabs switch views, also with the arrow keys", async ({ page }) => {
  await openApp(page);
  await ready(page);
  await expect(viewTabs(page).getByRole("tab")).toHaveText(["Overview", "Proofread", "Library", "Export", "Events", "Config"]);
  await expect(viewTab(page, "Overview")).toHaveAttribute("aria-selected", "true");

  await viewTab(page, "Library").click();
  await expect(page).toHaveURL(/#\/library$/);
  await expect(page.getByRole("tablist", { name: "Library" })).toBeVisible();

  await viewTab(page, "Library").press("ArrowRight");
  await expect(page).toHaveURL(/#\/export$/);
  await expect(viewTab(page, "Export")).toBeFocused();
  await expect(sheet(page).getByRole("region", { name: "New export" })).toBeVisible();

  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("ArrowLeft");
  await expect(page).toHaveURL(/#\/overview$/);
  await page.keyboard.press("ArrowLeft");
  await expect(page).toHaveURL(/#\/config$/);
  await expect(viewTab(page, "Config")).toBeFocused();
  await expect(viewTab(page, "Config")).toHaveAttribute("tabindex", "0");
  await expect(viewTab(page, "Overview")).toHaveAttribute("tabindex", "-1");
});

test("deep links open the export view and the global settings sections", async ({ page }) => {
  await openApp(page, { hash: "#/export" });
  await expect(viewTab(page, "Export")).toHaveAttribute("aria-selected", "true");
  await expect(sheet(page).getByRole("region", { name: "Export history" })).toBeVisible();

  // The ⋯ menu's Configure entry is a view of the same sheet.
  await sidebar(page).getByRole("button", { name: "Actions for Test Book" }).click();
  await page.getByRole("menuitem", { name: "Configure" }).click();
  await expect(page).toHaveURL(/#\/config$/);
  await expect(sheet(page).getByRole("heading", { level: 1, name: "Project settings" })).toBeVisible();

  // Settings replace the project list with their own section list.
  await sidebar(page).getByRole("button", { name: "Settings", exact: true }).click();
  await expect(page).toHaveURL(/#\/settings$/);
  await expect(sidebar(page)).toHaveCount(0);
  const sections = page.getByRole("navigation", { name: "Settings navigation" });
  await expect(sections.getByRole("link", { name: "General" })).toHaveAttribute("aria-current", "page");
  await expect(sheet(page).getByRole("heading", { level: 1, name: "General" })).toBeVisible();
  await expect(viewTabs(page)).toHaveCount(0);
  await expect(page).toHaveTitle("Settings · Wenyi");

  await sections.getByRole("link", { name: "Workflow" }).click();
  await expect(page).toHaveURL(/#\/settings\/workflow$/);
  await expect(sheet(page).getByRole("heading", { level: 1, name: "Workflow" })).toBeVisible();
  await expect(sections.getByRole("link", { name: "Workflow" })).toHaveAttribute("aria-current", "page");

  // Back returns to the project view the settings were opened from.
  await page.getByRole("complementary", { name: "Settings" }).getByRole("button", { name: "Back" }).click();
  await expect(page).toHaveURL(/#\/config$/);
  await expect(projectRow(page, "Test Book")).toHaveAttribute("aria-current", "true");

  await page.goto("/#/settings/advanced");
  await expect(sheet(page).getByRole("heading", { level: 1, name: "Advanced" })).toBeVisible();
  await page.goto("/#/settings/no-such-section");
  await expect(sheet(page).getByRole("heading", { level: 1, name: "General" })).toBeVisible();
  await page.goto("/#/no-such-view");
  await ready(page);
  await expect(viewTab(page, "Overview")).toHaveAttribute("aria-selected", "true");
});

test("an empty library offers to create the first project, and the dialog returns focus", async ({ page }) => {
  await openApp(page, { project: "", overrides: { "/projects": [] } });
  await expect(sidebar(page).getByText("No projects yet", { exact: true })).toBeVisible();
  await expect(sheet(page).getByText("No projects yet.", { exact: true })).toBeVisible();
  await expect(viewTabs(page)).toHaveCount(0);

  const trigger = sidebar(page).getByRole("button", { name: "Create project", exact: true });
  await trigger.click();
  const dialog = page.getByRole("dialog", { name: "Create project" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByLabel("Project name")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
});

test("theme and interface language apply at once and persist", async ({ page }) => {
  await openApp(page, { hash: "#/settings" });
  await choose(sheet(page), "Theme", "Dark");
  await expect(page.locator("html")).toHaveClass(/\bdark\b/);

  await choose(sheet(page), "Interface language", "简体中文");
  await expect(page.locator("html")).toHaveAttribute("lang", "zh-CN");
  await expect(page.getByRole("navigation", { name: "设置导航" })).toBeVisible();
  await expect(sheet(page).getByRole("combobox", { name: "界面语言" })).toHaveText("简体中文");

  await page.reload();
  await expect(page.locator("html")).toHaveClass(/\bdark\b/);
  await expect(page.locator("html")).toHaveAttribute("lang", "zh-CN");
  await page.getByRole("button", { name: "返回" }).click();
  await expect(page.getByRole("tablist", { name: "一级视图" }).getByRole("tab"))
    .toHaveText(["总览", "校阅", "资料", "导出", "事件", "配置"]);
  await expect(page).toHaveTitle("项目总览 · wenyi（Test Book）");
  await expect(projectRow(page, "Test Book", page.getByRole("complementary", { name: "项目列表" })))
    .toHaveAttribute("aria-current", "true");

  await page.goto("/#/settings");
  await choose(sheet(page), "界面语言", "English");
  await choose(sheet(page), "Theme", "Light");
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await expect(page.locator("html")).not.toHaveClass(/\bdark\b/);
  await expect(page.getByRole("navigation", { name: "Settings navigation" })).toBeVisible();
});
