import { expect, type Page } from "@playwright/test";
import { test } from "./upload-fixture";

import {
  fakeApi,
  pid,
  project,
  workflow,
  effective,
  configuration,
  capabilities,
  globalConfiguration,
} from "../../../packages/ui/sandbox/fixtures";

test("creates a multilingual project and waits for background parsing", async ({
  page,
  captureUpload,
}, testInfo) => {
  await fakeApi(page);
  let status = "parsing";
  await page.route(`**/api/projects/${pid}`, (r) =>
    r.fulfill({
      json: {
        ...project,
        fmt: "docx",
        status,
        initialized: false,
        source_meta: { original_filename: "test.docx" },
      },
    }),
  );
  let created: Record<string, unknown> | undefined;
  let uploaded = false;
  await captureUpload(async form => {
    created = JSON.parse(String(form.get("project")));
    const source = form.get("file") as File;
    uploaded =
      source.name === "test.docx" && (await source.text()) === "fixture";
    return {
      json: { ...project, fmt: "docx", status: "parsing", initialized: false },
    };
  });
  await page.route(`**/api/projects/${pid}/preview`, async (r) =>
    r.fulfill({
      json: {
        title: "Document",
        fmt: "docx",
        chapter_count: 1,
        total_word_count: 12,
        chapters: [{ index: 0, title: "One", word_count: 12 }],
      },
    }),
  );
  // A parse job reports itself the way the backend does: its own kind and stage.
  await page.route(`**/api/projects/${pid}/workflow`, (r) =>
    r.fulfill({
      json: {
        ...workflow,
        kind: "parse",
        status: status === "parsing" ? "running" : "done",
        stages: [{ id: "parse", label: "parse", enabled: true }],
        progress: status === "parsing"
          ? { project_id: pid, run_id: workflow.run_id, label: "progress.stage.parsing" }
          : null,
      },
    }),
  );
  let started = false;
  await page.route(`**/api/projects/${pid}/translate`, async (r) => {
    started = true;
    await r.fulfill({
      json: { job_id: "translate-1", kind: "translate", project_id: pid },
    });
  });
  await page.goto("/projects/new");
  await page
    .getByLabel("Project name", { exact: true })
    .fill("Multilingual document");
  await page.getByLabel("Target language", { exact: true }).click();
  await page.getByRole("option", { name: "English (en)", exact: true }).click();
  await expect(page.getByLabel("Translation workflow")).toHaveCount(0);
  const create = page.getByRole("button", {
    name: "Create project",
    exact: true,
  });
  await expect(create).toBeDisabled();
  expect(created).toBeUndefined();
  await expect(
    page.getByRole("switch", { name: "Prepare before translating" }),
  ).not.toBeChecked();
  const browseFiles = page.getByRole("button", {
    name: "Browse files",
    exact: true,
  });
  await expect(browseFiles).toBeVisible();
  await expect(
    page.getByText("Drop a file here", { exact: true }),
  ).toBeVisible();
  await browseFiles
    .locator("..")
    .screenshot({ path: testInfo.outputPath("upload-control-desktop.png") });
  await page.setViewportSize({ width: 1024, height: 844 });
  await browseFiles
    .locator("..")
    .screenshot({ path: testInfo.outputPath("upload-control-compact.png") });
  await page.setViewportSize({ width: 1280, height: 720 });
  const chooserPromise = page.waitForEvent("filechooser");
  await browseFiles.focus();
  await browseFiles.press("Enter");
  const chooser = await chooserPromise;
  await chooser.setFiles({
    name: "test.docx",
    mimeType:
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    buffer: Buffer.from("fixture"),
  });
  await expect(create).toBeEnabled();
  expect(created).toBeUndefined();
  await create.click();
  await expect(page).toHaveURL(`/projects/${pid}`);
  const panel = page.getByRole("region", { name: "Current workflow", exact: true });
  await expect(panel.getByRole("status")).toContainText("Parsing the source…");
  await expect(panel.getByRole("listitem").first()).toHaveAttribute("aria-current", "step");
  await expect(browseFiles).toHaveCount(0);
  expect(uploaded).toBe(true);
  expect(created?.target_lang).toBe("en");
  expect(created).not.toHaveProperty("strategy");
  expect(created?.prepare).toBe(false);
  const start = page.getByRole("button", { name: "Start translation", exact: true });
  await expect(start).toHaveCount(0);
  expect(started).toBe(false);
  status = "uploaded";
  await expect(start).toBeEnabled();
  await start.click();
  await expect.poll(() => started).toBe(true);
  await expect(page).toHaveURL(`/projects/${pid}`);
});

test("the overview carries no obsolete QA actions", async ({
  page,
}) => {
  await fakeApi(page);
  await page.goto(`/projects/${pid}`);
  await expect(page.getByText("Total usage & run time")).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Current workflow", exact: true }).getByRole("listitem"),
  ).toHaveCount(3);
  await expect(
    page.getByText("Consistency check", { exact: true }),
  ).toHaveCount(0);
  await expect(page.getByText("Back-translation findings")).toHaveCount(0);
});

test("autofix defaults on in project settings and review sends no temporary override", async ({
  page,
}) => {
  await fakeApi(page);
  let saved = { ...effective, pipeline: { ...effective.pipeline } };
  await page.route(`**/api/projects/${pid}/config`, async (r) => {
    if (r.request().method() === "PUT")
      saved = JSON.parse(r.request().postDataJSON().yaml);
    await r.fulfill({
      json: { ...configuration, effective: saved, yaml: JSON.stringify(saved) },
    });
  });
  let request: Record<string, unknown> | undefined;
  await page.route(`**/api/projects/${pid}/review/run`, async (r) => {
    request = r.request().postDataJSON();
    await r.fulfill({
      json: { job_id: "review-1", kind: "review", project_id: pid },
    });
  });
  await page.goto(`/projects/${pid}/settings`);
  await expect(
    page.getByLabel("Apply autofixes to the saved translation after review"),
  ).toBeChecked();
  await page
    .getByLabel("Apply autofixes to the saved translation after review")
    .uncheck();
  await expect.poll(() => saved.pipeline.review_autofix).toBe(false);
  await page.reload();
  await expect(
    page.getByLabel("Apply autofixes to the saved translation after review"),
  ).not.toBeChecked();
  await page
    .getByRole("link", { name: "Whole-book review", exact: true })
    .click();
  await expect(page.getByRole("checkbox")).toHaveCount(0);
  await page
    .getByRole("button", { name: "Run whole-book review", exact: true })
    .click();
  await expect.poll(() => request).toEqual({});
});

test("failed manual edit keeps the draft and does not show a success state", async ({
  page,
}) => {
  await fakeApi(page);
  await page.route(`**/api/projects/${pid}/review/0/segments/0`, async (r) =>
    r.fulfill({ status: 409, json: { detail: "项目正在执行任务" } }),
  );
  await page.goto(`/projects/${pid}/proofreading/0`);
  await page
    .getByText("Original translation", { exact: true })
    .click({ button: "right" });
  await page
    .getByRole("menuitem", { name: "Edit translation", exact: true })
    .click();
  await page.getByLabel("Edit translation").fill("Keep this draft");
  await page.getByRole("button", { name: "Save translation" }).click();
  await expect(page.getByRole("alert")).toContainText("项目正在执行任务");
  await expect(page.getByLabel("Edit translation")).toHaveValue(
    "Keep this draft",
  );
  await expect(
    page.getByText("Translation saved", { exact: true }),
  ).toHaveCount(0);
});

test("applying advanced configuration reports validation errors", async ({
  page,
}, testInfo) => {
  await fakeApi(page);
  await page.route(`**/api/projects/${pid}/config`, async (r) =>
    r.request().method() === "PUT" ? r.fulfill({
      status: 422,
      json: { detail: "Unknown pipeline option invalid_option" },
    }) : r.fallback(),
  );
  await page.goto(`/projects/${pid}/settings`);
  await expect(
    page.getByRole("heading", { name: "Advanced YAML configuration", exact: true }),
  ).toBeVisible();
  await page.screenshot({
    path: testInfo.outputPath("settings.png"),
    fullPage: true,
  });
  await page
    .getByRole("textbox", { name: "Advanced YAML configuration", exact: true })
    .fill("pipeline:\n  invalid_option: true");
  await page
    .getByRole("button", { name: "Apply YAML", exact: true })
    .click();
  await expect(page.getByRole("alert")).toContainText("invalid_option");
});

test("authenticates the progress socket before displaying project events", async ({
  page,
}) => {
  await fakeApi(page, {
    [`/projects/${pid}`]: { ...project, status: "translating" },
    [`/projects/${pid}/workflow`]: { ...workflow, status: "running" },
  });
  await page.addInitScript(() =>
    localStorage.setItem("wenyi_token", "test-auth-token"),
  );
  const messages: unknown[] = [];
  await page.routeWebSocket("**/ws/projects/*/progress", (socket) => {
    socket.onMessage((raw) => {
      const message = JSON.parse(String(raw));
      messages.push(message);
      if (message.token !== "test-auth-token") return;
      socket.send(
        JSON.stringify({
          kind: "progress",
          project_id: pid,
          run_id: workflow.run_id,
          label: "Authenticated event",
          done: 1,
          total: 1,
        }),
      );
    });
  });
  await page.goto(`/projects/${pid}`);
  await expect.poll(() => messages[0]).toEqual({ token: "test-auth-token" });
  await expect(page.getByRole("status")).toContainText("Authenticated event");
  await expect(page.getByRole("status")).toContainText("(1/1)");
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("global API provider form saves endpoint and model changes", async ({
  page,
}) => {
  const settings = {
    ...effective,
    llm: {
      preset: "deepseek",
      providers: { deepseek: { kind: "deepseek" } },
      models: {
        "deepseek/deepseek-chat": {
          options: { thinking: true },
        },
      },
      routes: { "translation.body": { model: "deepseek/deepseek-chat" } },
    },
  };
  await fakeApi(page, {
    "/capabilities": {
      ...capabilities,
      providers: ["deepseek", "openai-compatible"],
    },
    "/settings": {
      ...globalConfiguration,
      effective: settings,
      yaml: JSON.stringify(settings),
    },
  });
  await page.goto("/settings/providers");
  await page.getByRole("button", { name: "Edit provider deepseek" }).click();
  await page
    .getByRole("dialog")
    .getByLabel("API provider", { exact: true })
    .click();
  await page.getByRole("option", { name: "openai-compatible", exact: true }).click();
  await page.getByLabel("API base URL").fill("https://example.com/v1");
  await page.getByLabel("API key environment variable").fill("CUSTOM_API_KEY");
  await page.getByLabel("Model name", { exact: true }).fill("custom-model");
  const request = page.waitForRequest(
    (r) => r.method() === "PUT" && r.url().endsWith("/settings"),
  );
  await page
    .getByRole("button", { name: "Save provider", exact: true })
    .click();
  const saved = JSON.parse((await request).postDataJSON().yaml);
  expect(saved.llm.providers.deepseek).toMatchObject({
    kind: "openai-compatible",
    base_url: "https://example.com/v1",
    api_key_env: "CUSTOM_API_KEY",
  });
  expect(saved.llm.routes["translation.body"].model).toBe("deepseek/custom-model");
  expect(saved.llm.models["deepseek/custom-model"].options).toEqual({});
  expect(saved.pipeline).toEqual(settings.pipeline);
});

test("workflow snapshot and cached progress survive a page reload", async ({
  page,
}) => {
  await fakeApi(page, {
    [`/projects/${pid}`]: { ...project, status: "paused" },
    [`/projects/${pid}/workflow`]: {
      source: "snapshot",
      kind: "translation",
      status: "paused",
      run_id: "run-a",
      stages: [
        { id: "translation", label: "分批翻译章节", enabled: true },
        { id: "review", label: "全书审校", enabled: false },
      ],
      progress: {
        kind: "translation",
        project_id: pid,
        label: "正在翻译第 3 章",
        done: 2,
        total: 5,
        run_id: "run-a",
      },
    },
  });
  await page.goto(`/projects/${pid}`);
  await expect(
    page.getByRole("region", { name: "Current workflow" }),
  ).toBeVisible();
  await expect(
    page.getByText("正在翻译第 3 章", { exact: false }),
  ).toBeVisible();
  // The paused state is the phase's caption; the line under it keeps the stage.
  await expect(
    page.getByRole("region", { name: "Current workflow" }).getByRole("listitem").nth(1),
  ).toContainText("Paused");
  await expect(page.getByRole("status")).toContainText("(2/5)");
  await page.reload();
  await expect(
    page.getByText("正在翻译第 3 章", { exact: false }),
  ).toBeVisible();
});
