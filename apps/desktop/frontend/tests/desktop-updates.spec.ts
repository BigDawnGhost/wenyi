import { expect, test } from "@playwright/test";
import { fakeApi, globalConfiguration } from "../../../../packages/ui/sandbox/fixtures";

const releaseNotes = `# Wenyi 1.1.0

Shared bilingual preface / 公共说明

## English

English release summary.

### Improvements

- **Better updates** with \`Markdown\`.
- ~~Old behavior~~
- [x] Completed

> Keep your workspace.

| Feature | Status |
| --- | --- |
| Updates | Ready |

\`\`\`markdown
## 中文
---
\`\`\`

---

# v1.1.0 — 中文标题

## 中文

中文更新说明。

### 改进

- **更新体验**支持 \`Markdown\`。

---

[Full changelog / 完整变更记录](https://example.com/changelog)
`;

async function setup(
  page: import("@playwright/test").Page,
  mode = "automatic",
  phase = "available",
  notes = releaseNotes,
  options: { downloaded?: number; total?: number | null; failFirstDownload?: boolean } = {},
) {
  const { failFirstDownload = false, ...transfer } = options;
  await page.addInitScript(({ mode, phase, notes, transfer, failFirstDownload }) => {
    let failDownload = failFirstDownload;
    const status = {
      currentVersion: "1.0.0", mode, phase, version: "1.1.0",
      notes, downloaded: 0, total: 100,
      error: undefined as string | undefined,
      ...transfer,
    };
    Object.assign(window, {
      __UPDATE_COMMANDS__: [] as string[],
      __WENYI_DESKTOP__: { apiBase: `${location.origin}/api`, token: "fixture" },
      __TAURI_INTERNALS__: {
        invoke: async (command: string) => {
          if (!command.startsWith("desktop_update_")) return null;
          (window as unknown as { __UPDATE_COMMANDS__: string[] }).__UPDATE_COMMANDS__.push(command);
          if (command === "desktop_update_status") return { ...status };
          if (command === "desktop_update_check") status.phase = "available";
          if (command === "desktop_update_download") {
            status.error = undefined;
            status.phase = "downloading";
            status.downloaded = 50;
            setTimeout(() => {
              if (failDownload) {
                failDownload = false;
                status.phase = "available";
                status.error = "download_failed";
              } else {
                status.phase = "ready";
                status.downloaded = 100;
              }
            }, 1500);
          }
          if (command === "desktop_update_install") {
            // The native command rejects with { code, message }, not a sentence.
            status.error = "busy";
            status.phase = "ready";
            throw { code: "update_busy", message: "Wenyi is busy." };
          }
        },
      },
    });
  }, { mode, phase, notes, transfer, failFirstDownload });
  await fakeApi(page);
  await page.goto("/settings/updates");
}

test("release notes open separately and render only English Markdown", async ({ page }) => {
  await setup(page);
  const section = page.getByTestId("desktop-updates");
  await expect(section).not.toContainText("English release summary.");
  await expect(section.getByRole("button", { name: "Open releases" })).toHaveCount(0);
  const opener = section.getByRole("button", { name: "View release notes", exact: true });
  await opener.click();
  const dialog = page.getByRole("dialog", { name: "Release notes", exact: true });
  await expect(dialog).toContainText("English release summary.");
  await expect(dialog).not.toContainText("中文更新说明");
  await expect(dialog).not.toContainText("公共说明");
  await expect(dialog).not.toContainText("中文标题");
  await expect(dialog).not.toContainText("Full changelog");
  await expect(dialog.getByRole("heading", { name: "Improvements", exact: true })).toBeVisible();
  await expect(dialog.locator("li strong")).toHaveText("Better updates");
  await expect(dialog.locator("li code")).toHaveText("Markdown");
  await expect(dialog.locator("del")).toHaveText("Old behavior");
  await expect(dialog.getByRole("checkbox")).toBeChecked();
  await expect(dialog.getByRole("table")).toContainText("Ready");
  await expect(dialog.locator("blockquote")).toContainText("Keep your workspace.");
  await expect(dialog.locator("pre code")).toHaveText("## 中文\n---\n");
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(opener).toBeFocused();
  expect(await page.evaluate(() =>
    (window as unknown as { __UPDATE_COMMANDS__: string[] }).__UPDATE_COMMANDS__.every(
      command => command === "desktop_update_status",
    ),
  )).toBe(true);
});

test("About polls downloads and confirms installation with busy feedback", async ({ page }) => {
  await setup(page);
  const section = page.getByTestId("desktop-updates");
  await expect(section).toContainText("Current version: 1.0.0");
  await expect(page.getByRole("navigation", { name: "Settings navigation" }).getByRole("link").last())
    .toHaveText("About");
  await section.getByRole("button", { name: "Check for updates" }).click();
  await section.getByRole("button", { name: "Download update" }).click();
  await expect(section.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "50");
  await page.getByRole("button", { name: "Back", exact: true }).click();
  await expect(section).toHaveCount(0);
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await page.getByRole("link", { name: "About", exact: true }).click();
  await section.getByRole("button", { name: "Install and restart", exact: true }).click();
  await expect(section.getByRole("alertdialog")).toBeVisible();
  await section.getByRole("button", { name: "Confirm install and restart" }).click();
  await expect(section.getByRole("alert")).toContainText("all project jobs and native exports");
});

test("a background download failure is shown and the download can be retried", async ({ page }) => {
  await setup(page, "automatic", "available", releaseNotes, { failFirstDownload: true });
  const section = page.getByTestId("desktop-updates");
  const download = section.getByRole("button", { name: "Download update" });
  await download.click();
  await expect(section.getByRole("alert")).toHaveText("Download failed. Please retry the download.");
  await download.click();
  await expect(section.getByRole("button", { name: "Install and restart", exact: true })).toBeEnabled();
  await expect(section.getByRole("alert")).toHaveCount(0);
});

test("update transfers show readable sizes and theme-aware progress", async ({ page }, testInfo) => {
  await setup(page, "automatic", "downloading", releaseNotes, {
    downloaded: 64 * 1024 * 1024, total: 128 * 1024 * 1024,
  });
  const section = page.getByTestId("desktop-updates");
  await expect(section).toContainText("64.0 MB / 128.0 MB");
  await expect(section).toContainText("50%");
  await expect(section.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "50");
  await section.screenshot({ path: testInfo.outputPath("update-progress.png") });
  const fill = section.getByRole("progressbar").locator("div");
  const lightGradient = await fill.evaluate(element => getComputedStyle(element).backgroundImage);
  expect(lightGradient).toContain("linear-gradient");
  await page.evaluate(() => document.documentElement.classList.add("dark"));
  await expect(fill).toHaveCSS("background-image", /linear-gradient/);
  await expect.poll(() => fill.evaluate(element => getComputedStyle(element).backgroundImage))
    .not.toBe(lightGradient);
  await section.screenshot({ path: testInfo.outputPath("update-progress-dark.png") });
});

for (const total of [null, 0]) {
  test(`unknown download size ${total} never invents a percentage`, async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await setup(page, "automatic", "downloading", releaseNotes, { downloaded: 1024, total });
    const section = page.getByTestId("desktop-updates");
    await expect(section).toContainText("1.0 KB downloaded · total size unknown");
    await expect(section.getByRole("progressbar")).not.toHaveAttribute("aria-valuenow");
    await expect(section.getByRole("progressbar").locator("div")).toHaveCSS("animation-name", "none");
  });
}

for (const phase of ["checking", "installing"]) {
  test(`${phase} is indeterminate rather than reusing downloaded bytes`, async ({ page }) => {
    await setup(page, "automatic", phase, releaseNotes, { downloaded: 100, total: 100 });
    const section = page.getByTestId("desktop-updates");
    await expect(section.getByRole("progressbar")).not.toHaveAttribute("aria-valuenow");
    await expect(section).not.toContainText("100%");
  });
}

for (const mode of ["manual", "unconfigured"]) {
  test(`${mode} offers notes without a release opener or native download/install`, async ({ page }) => {
    await setup(page, mode);
    const section = page.getByTestId("desktop-updates");
    await expect(section).toContainText("Automatic installation is unavailable");
    await expect(section.getByRole("button", { name: "Open releases" })).toHaveCount(0);
    await section.getByRole("button", { name: "View release notes", exact: true }).click();
    await expect(page.getByRole("dialog")).toContainText("English release summary.");
    await expect(section.getByRole("button", { name: "Download update" })).toHaveCount(0);
    await expect(section.getByRole("button", { name: "Install and restart" })).toHaveCount(0);
  });
}

test("a YAML draft prevents installation until discarded", async ({ page }) => {
  await setup(page, "automatic", "ready");
  await page.getByRole("link", { name: "Advanced", exact: true }).click();
  const yaml = page.getByRole("textbox", { name: "Advanced YAML configuration" });
  await expect(yaml).toBeVisible();
  await yaml.fill((await yaml.inputValue()) + "\n# changed");
  await page.getByRole("link", { name: "About", exact: true }).click();
  await expect(page.getByRole("button", { name: "Install and restart", exact: true })).toBeDisabled();
  await page.getByRole("link", { name: "Advanced", exact: true }).click();
  await page.getByRole("button", { name: "Discard changes", exact: true }).click();
  await page.getByRole("link", { name: "About", exact: true }).click();
  await expect(page.getByRole("button", { name: "Install and restart", exact: true })).toBeEnabled();
});

test("Chinese update labels remain Desktop-only", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("wenyi.locale", "zh-CN"));
  await setup(page);
  await expect(page.getByRole("heading", { name: "关于", level: 1, exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "检查更新", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "打开发布页面" })).toHaveCount(0);
  await page.getByRole("button", { name: "查看更新日志", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "更新日志", exact: true });
  await expect(dialog).toContainText("中文更新说明");
  await expect(dialog).not.toContainText("English release summary.");
  await expect(dialog).not.toContainText("Full changelog");
  await expect(dialog.getByRole("heading", { name: "改进", exact: true })).toBeVisible();
  await expect(dialog.locator("strong")).toHaveText("更新体验");
});

test("release notes follow interface language changes without another update check", async ({ page }) => {
  await setup(page);
  await page.getByRole("link", { name: "General", exact: true }).click();
  await page.getByLabel("Interface language", { exact: true }).click();
  await page.getByRole("option", { name: "简体中文", exact: true }).click();
  await page.getByRole("link", { name: "关于", exact: true }).click();
  await page.getByRole("button", { name: "查看更新日志", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "更新日志", exact: true });
  await expect(dialog).toContainText("中文更新说明");
  await expect(dialog).not.toContainText("English release summary.");
  await dialog.getByRole("button", { name: "关闭", exact: true }).click();
  await page.getByRole("link", { name: "通用", exact: true }).click();
  await page.getByLabel("界面语言", { exact: true }).click();
  await page.getByRole("option", { name: "English", exact: true }).click();
  await page.getByRole("link", { name: "About", exact: true }).click();
  await page.getByRole("button", { name: "View release notes", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText("English release summary.");
  await expect(page.getByRole("dialog")).not.toContainText("中文更新说明");
});

for (const [locale, label] of [
  ["en", "**EN**"],
  ["en", "eNgLiSh"],
  ["zh-CN", "简体中文"],
  ["zh-CN", "ZH-cn"],
] as const) {
  test(`${locale} recognizes ${label} headings with CRLF and no divider`, async ({ page }) => {
    await page.addInitScript(locale => localStorage.setItem("wenyi.locale", locale), locale);
    const chinese = locale === "zh-CN";
    const notes = [
      `## ${chinese ? "English" : label}`,
      "",
      "English section.",
      "",
      `## ${chinese ? label : "中文"}`,
      "",
      "中文分区。",
      "",
      "## Shared footer / 共用页脚",
      "",
      "Do not show the footer.",
    ].join("\r\n");
    await setup(page, "automatic", "available", notes);
    await page.getByRole("button", { name: chinese ? "查看更新日志" : "View release notes", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText(chinese ? "中文分区。" : "English section.");
    await expect(dialog).not.toContainText(chinese ? "English section." : "中文分区。");
    await expect(dialog).not.toContainText("Do not show the footer.");
  });
}

test("long Chinese Markdown scrolls inside a narrow dialog with its close button visible", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 600 });
  await page.addInitScript(() => localStorage.setItem("wenyi.locale", "zh-CN"));
  const paragraphs = Array.from({ length: 40 }, (_, index) => `第 ${index + 1} 项更新：改进桌面端更新体验。`);
  await setup(page, "automatic", "available", `## 中文\n\n${paragraphs.join("\n\n")}\n\n最后一项更新。`);
  await page.getByRole("button", { name: "查看更新日志", exact: true }).click();
  const dialog = page.getByRole("dialog");
  const close = dialog.getByRole("button", { name: "关闭", exact: true });
  await expect(close).toBeInViewport();
  const bounds = await dialog.boundingBox();
  expect(bounds).not.toBeNull();
  expect(bounds!.x).toBeGreaterThanOrEqual(0);
  expect(bounds!.y).toBeGreaterThanOrEqual(0);
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(375);
  expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(600);
  await dialog.getByText("最后一项更新。", { exact: true }).scrollIntoViewIfNeeded();
  await expect(dialog.getByText("最后一项更新。", { exact: true })).toBeInViewport();
  await expect(close).toBeInViewport();
  await close.click();
  await expect(dialog).toHaveCount(0);
});

for (const [locale, notes] of [
  ["en", "## 中文\n\n仅中文说明。"],
  ["zh-CN", "## English\n\nEnglish only."],
  ["en", "Unmarked legacy notes / 未分区的旧说明"],
  ["zh-CN", ""],
] as const) {
  test(`${locale} shows a localized empty state for ${JSON.stringify(notes)}`, async ({ page }) => {
    await page.addInitScript(locale => localStorage.setItem("wenyi.locale", locale), locale);
    await setup(page, "automatic", "available", notes);
    const chinese = locale === "zh-CN";
    await page.getByRole("button", { name: chinese ? "查看更新日志" : "View release notes", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText(chinese
      ? "此版本暂无中文更新日志。"
      : "No English release notes are available for this version.");
    await expect(dialog).not.toContainText("仅中文说明");
    await expect(dialog).not.toContainText("English only.");
    await expect(dialog).not.toContainText("Unmarked legacy notes");
  });
}

test("Markdown never executes HTML or loads remote images or external navigation", async ({ page }) => {
  let remoteImageRequested = false;
  await page.route("https://example.com/tracker.png", async route => {
    remoteImageRequested = true;
    await route.abort();
  });
  await setup(page, "automatic", "available", `## English

<script>window.__NOTES_EXECUTED__ = true</script>

<img src="invalid" onerror="window.__NOTES_EXECUTED__ = true">

[Unsafe](javascript:alert(1))
[Reference](https://example.com/reference)
![Image description](https://example.com/tracker.png)
`);
  await page.getByRole("button", { name: "View release notes", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Unsafe");
  await expect(dialog).toContainText("Reference");
  await expect(dialog).toContainText("Image description");
  await expect(dialog.locator("script, img, a")).toHaveCount(0);
  expect(await page.evaluate(() =>
    (window as unknown as { __NOTES_EXECUTED__?: boolean }).__NOTES_EXECUTED__,
  )).toBeUndefined();
  expect(remoteImageRequested).toBe(false);
});

test("Chinese GFM footnotes also localize the accessible heading", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("wenyi.locale", "zh-CN"));
  await setup(page, "automatic", "available", `## English

English note.[^en]

[^en]: English footnote.

## 中文

中文说明。[^zh]

[^zh]: 中文注释内容。
`);
  await page.getByRole("button", { name: "查看更新日志", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("中文注释内容。");
  await expect(dialog.getByRole("heading", { name: "注释", exact: true })).toHaveCount(1);
  await expect(dialog).not.toContainText("Footnotes");
  await expect(dialog).not.toContainText("English footnote.");
});

test("unsaved and pending credential inputs block installation", async ({ page }) => {
  await setup(page, "automatic", "ready");
  const connection = Object.keys(globalConfiguration.effective.llm.providers)[0];
  const status = { mode: "manual", storage: "session", available: true,
    requires_key: true, system_storage_available: false, environment: "FAKE_KEY" };
  await page.route("**/api/desktop/credentials", route => route.fulfill({ json: { [connection]: status } }));
  let finish!: () => void;
  const saved = new Promise<void>(resolve => { finish = resolve; });
  await page.route(`**/api/desktop/credentials/${connection}`, async route => {
    await saved;
    await route.fulfill({ json: status });
  });
  const install = page.getByRole("button", { name: "Install and restart", exact: true });
  await page.getByRole("link", { name: "Models & connections", exact: true }).click();
  const typed = page.getByLabel("OpenAI API key", { exact: true });
  await typed.fill("fake-unsaved-row-key");
  await page.getByRole("link", { name: "About", exact: true }).click();
  // Leaving the page discards the typed key together with its block.
  await expect(install).toBeEnabled();
  await page.getByRole("link", { name: "Models & connections", exact: true }).click();
  await expect(typed).toHaveValue("");
  await page.getByRole("group", { name: "DeepSeek", exact: true }).getByRole("button").click();
  await page.getByRole("button", { name: "Edit provider deepseek" }).click();
  await page.getByLabel("API key", { exact: true }).fill("fake-test-value");
  await page.getByRole("button", { name: "Save provider" }).click();
  await expect(page.getByRole("button", { name: "Save provider" })).toBeDisabled();
  finish();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByRole("link", { name: "About", exact: true }).click();
  await expect(install).toBeEnabled();
});

test("a settled update phase stops polling every second", async ({ page }) => {
  await page.addInitScript(() => {
    Object.assign(window, {
      __UPDATE_COMMANDS__: [] as string[],
      __WENYI_DESKTOP__: { apiBase: `${location.origin}/api`, token: "fixture" },
      __TAURI_INTERNALS__: {
        invoke: async (command: string) => {
          if (command !== "desktop_update_status") return null;
          (window as unknown as { __UPDATE_COMMANDS__: string[] })
            .__UPDATE_COMMANDS__.push(command);
          return {
            currentVersion: "1.0.0", mode: "automatic", phase: "current",
            downloaded: 0, total: 100,
          };
        },
      },
    });
  });
  await fakeApi(page);
  await page.clock.install({ time: new Date("2025-01-01T00:00:00Z") });
  await page.goto("/settings/updates");
  const section = page.getByTestId("desktop-updates");
  await expect(section).toContainText("You are up to date.");
  const polls = () => page.evaluate(() =>
    (window as unknown as { __UPDATE_COMMANDS__: string[] }).__UPDATE_COMMANDS__.length);
  const settled = await polls();
  await page.clock.runFor(10_000);
  // A settled phase cannot change on its own, so ten seconds add no IPC calls.
  expect(await polls()).toBe(settled);
  await page.clock.runFor(60_000);
  // Only the slow safety net runs, never the one-second cadence.
  expect(await polls() - settled).toBeLessThanOrEqual(3);
});
