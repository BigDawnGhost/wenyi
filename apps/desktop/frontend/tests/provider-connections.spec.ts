import { expect, test, type Page } from "@playwright/test";
import { fakeApi, globalConfiguration } from "../../../../packages/ui/sandbox/fixtures";

type Status = {
  mode: string; storage: string | null; available: boolean; environment: string | null;
  system_storage_available: boolean; requires_key: boolean;
};
const missing: Status = {
  mode: "environment", storage: null, available: false, environment: "FAKE_KEY",
  system_storage_available: true, requires_key: true,
};
const manual: Status = { ...missing, mode: "manual", storage: "system", available: true, environment: null };
type Llm = {
  providers: Record<string, Record<string, unknown>>;
  models: Record<string, unknown>;
  routes: Record<string, { model: string }>;
};

/** One settings document and key store, so each test observes what a key entry really wrote. */
async function setup(page: Page, {
  statuses = { deepseek: missing } as Record<string, Status>,
  listing = { ok: true, category: "ok", models: ["model-a", "model-b"] } as object,
  llm = {} as Partial<Llm>,
} = {}) {
  await page.addInitScript(() => Object.assign(window, {
    __OPENED__: [] as unknown[],
    __WENYI_DESKTOP__: { apiBase: `${location.origin}/api`, token: "fixture" },
    __TAURI_INTERNALS__: {
      invoke: async (command: string, args: unknown) => {
        if (command === "desktop_open_provider_console")
          (window as unknown as { __OPENED__: unknown[] }).__OPENED__.push(args);
        return null;
      },
    },
  }));
  const base = globalConfiguration.effective;
  const effective = { ...base, llm: { ...base.llm, ...llm } };
  const state = {
    saved: { ...globalConfiguration, effective, yaml: JSON.stringify(effective) },
    statuses: { ...statuses },
    listing,
    failKey: false,
    order: [] as string[],
    listings: [] as Record<string, unknown>[],
    keys: [] as [string, unknown][],
    llm: () => state.saved.effective.llm as unknown as Llm,
  };
  await fakeApi(page);
  await page.route("**/api/settings", async route => {
    if (route.request().method() === "PUT") {
      state.order.push("settings");
      const { yaml, revision } = route.request().postDataJSON();
      expect(revision).toBe(state.saved.revision);
      state.saved = { ...state.saved, yaml, effective: JSON.parse(yaml), revision: revision + 1 };
    }
    await route.fulfill({ json: state.saved });
  });
  await page.route("**/api/settings/models/list", async route => {
    state.order.push("list");
    state.listings.push(route.request().postDataJSON());
    await route.fulfill({ json: { message: "", status_code: null, models: [], ...state.listing } });
  });
  await page.route("**/api/desktop/credentials", route => route.fulfill({
    json: Object.fromEntries(Object.keys(state.llm().providers)
      .map(id => [id, state.statuses[id] ?? missing])),
  }));
  await page.route("**/api/desktop/credentials/*", async route => {
    const id = decodeURIComponent(new URL(route.request().url()).pathname.split("/").pop()!);
    state.order.push("key");
    if (state.failKey) return route.fulfill({ status: 503, json: { detail: "Vault unavailable" } });
    state.keys.push([id, route.request().postDataJSON()]);
    state.statuses[id] = manual;
    await route.fulfill({ json: manual });
  });
  await page.goto("/settings/providers");
  return state;
}
const keyOf = (page: Page, name: string) => page.getByLabel(`${name} API key`, { exact: true });
const row = (page: Page, name: string) => page.getByRole("group", { name, exact: true });

test("pressing Enter on a pasted key verifies it, registers the provider and its default model", async ({ page }) => {
  const state = await setup(page);
  for (const name of ["DeepSeek", "OpenAI", "Gemini", "OpenRouter", "OpenCode Go", "OrcaRouter", "Xindu"])
    await expect(keyOf(page, name)).toHaveAttribute("type", "password");
  const key = keyOf(page, "Gemini");
  await key.fill(" fake-gemini-key ");
  await key.press("Enter");
  const toggle = row(page, "Gemini").getByRole("button", { name: "Gemini gemini-3.6-flash Configured", exact: true });
  await expect(toggle).toBeFocused();
  await expect(key).toHaveCount(0);
  expect(state.order).toEqual(["list", "settings", "key"]);
  expect(state.listings).toEqual([{ connection: null, provider: { kind: "gemini" }, api_key: "fake-gemini-key" }]);
  expect(state.keys).toEqual([["gemini", { mode: "manual", secret: "fake-gemini-key" }]]);
  expect(state.llm().providers).toMatchObject({ deepseek: {}, gemini: { kind: "gemini" } });
  expect(Object.keys(state.llm().models)).toEqual(expect.arrayContaining(["deepseek/deepseek-flash", "gemini/gemini-3.6-flash"]));
  expect(state.saved.yaml).not.toContain("fake-gemini-key");
  expect(await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))).not.toContain("fake-gemini");
});

test("a connection that is already registered only stores its key", async ({ page }) => {
  const state = await setup(page);
  await keyOf(page, "DeepSeek").fill("fake-deepseek-key");
  await row(page, "DeepSeek").getByRole("button", { name: "Save DeepSeek API key" }).click();
  await expect(row(page, "DeepSeek")).toContainText("Configured");
  expect(state.order).toEqual(["list", "key"]);
  expect(state.listings[0]).toMatchObject({ connection: "deepseek", api_key: "fake-deepseek-key" });
});

test("a provider without a default model asks for one from the list it just returned", async ({ page }) => {
  const state = await setup(page);
  const key = keyOf(page, "OpenRouter");
  await key.fill("fake-router-key");
  await key.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Choose OpenRouter models" });
  await expect(dialog.getByRole("searchbox")).toBeFocused();
  await dialog.getByRole("searchbox").fill("model-b");
  await expect(dialog.getByRole("checkbox")).toHaveCount(1);
  await dialog.getByRole("checkbox", { name: "model-b" }).check();
  await dialog.getByRole("searchbox").fill("org/unlisted");
  await dialog.getByRole("searchbox").press("Enter");
  await expect(dialog.getByRole("status")).toHaveText("2 selected");
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  const toggle = row(page, "OpenRouter").getByRole("button", { name: "OpenRouter 2 models Configured" });
  await expect(toggle).toBeFocused();
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await expect(row(page, "OpenRouter").getByRole("listitem")).toHaveText(["model-b", "org/unlisted"]);
  expect(Object.keys(state.llm().models)).toEqual(
    ["deepseek/deepseek-flash", "openrouter/model-b", "openrouter/org/unlisted"]);
  // The list came from the key check; it is not requested twice.
  expect(state.listings).toHaveLength(1);
});

test("a rejected key writes nothing and stays in its field for another try", async ({ page }) => {
  const state = await setup(page, { listing: { ok: false, category: "authentication_failed", status_code: 401 } });
  const key = keyOf(page, "OpenAI");
  await key.fill("fake-wrong-key");
  await key.press("Enter");
  await expect(row(page, "OpenAI").getByRole("alert")).toHaveText("Authentication failed. The key was not saved.");
  await expect(key).toHaveValue("fake-wrong-key");
  await expect(key).toBeFocused();
  await expect(key).toHaveAttribute("aria-invalid", "true");
  expect(state.order).toEqual(["list"]);
  state.listing = { ok: true, category: "ok", models: [] };
  await key.fill("fake-right-key");
  await expect(row(page, "OpenAI").getByRole("alert")).toHaveCount(0);
  await key.press("Enter");
  await expect(row(page, "OpenAI")).toContainText("Configured");
  expect(state.keys).toEqual([["openai", { mode: "manual", secret: "fake-right-key" }]]);
});

test("Xindu uses the returned model list and keeps the saved key on a rejected replacement", async ({ page }) => {
  const state = await setup(page);
  const xindu = row(page, "Xindu");
  const key = keyOf(page, "Xindu");
  await key.fill("fake-first-key");
  await key.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Choose Xindu models" });
  await expect(dialog.getByRole("searchbox")).toBeFocused();
  expect(state.listings).toEqual([{ connection: null, provider: { kind: "xindu" }, api_key: "fake-first-key" }]);
  await expect(dialog.getByRole("checkbox", { checked: true })).toHaveCount(0);
  await dialog.getByRole("checkbox", { name: "model-b" }).check();
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect(xindu.getByRole("button", { name: "Xindu model-b Configured" })).toBeFocused();
  expect(state.llm().models).toHaveProperty("xindu/model-b");
  expect(state.saved.yaml).not.toContain("fake-first-key");

  state.listing = { ok: false, category: "authentication_failed", status_code: 401 };
  await xindu.getByRole("button", { name: "Replace key" }).click();
  await key.fill("fake-rejected-key");
  await key.press("Enter");
  await expect(xindu.getByRole("alert")).toHaveText("Authentication failed. The key was not saved.");
  await expect(key).toBeFocused();
  expect(state.keys).toEqual([["xindu", { mode: "manual", secret: "fake-first-key" }]]);
});

test("an unreachable provider still stores the key and says it is unverified", async ({ page }) => {
  const state = await setup(page, { listing: { ok: false, category: "connection_failed" } });
  const key = keyOf(page, "OpenAI");
  await key.fill("fake-offline-key");
  await key.press("Enter");
  await expect(row(page, "OpenAI").getByRole("status")).toContainText("could not be verified. Could not connect");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(state.keys).toHaveLength(1);
});

test("a key that could not be stored is retried without registering the provider again", async ({ page }) => {
  const state = await setup(page);
  state.failKey = true;
  const key = keyOf(page, "Gemini");
  await key.fill("fake-retry-key");
  await key.press("Enter");
  await expect(row(page, "Gemini").getByRole("alert")).toHaveText("The key could not be saved. Press Enter to try again.");
  await expect(key).toHaveValue("fake-retry-key");
  await expect(key).toBeFocused();
  state.failKey = false;
  await key.press("Enter");
  await expect(row(page, "Gemini")).toContainText("Configured");
  expect(state.order.filter(step => step === "settings")).toHaveLength(1);
  expect(state.listings[1]).toMatchObject({ connection: "gemini" });
  expect(state.keys).toEqual([["gemini", { mode: "manual", secret: "fake-retry-key" }]]);
});

test("a finished check never takes focus from the next key being typed", async ({ page }) => {
  await setup(page);
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/settings/models/list", async route => {
    await gate;
    await route.fulfill({ json: { ok: true, category: "ok", message: "", status_code: null, models: ["model-a"] } });
  });
  await keyOf(page, "OpenRouter").fill("fake-first-key");
  await keyOf(page, "OpenRouter").press("Enter");
  await expect(row(page, "OpenRouter").getByRole("status")).toHaveText("Verifying…");
  const next = keyOf(page, "OpenAI");
  await next.fill("fake-second");
  await expect(row(page, "OpenAI").getByRole("button", { name: "Save OpenAI API key" })).toBeDisabled();
  release();
  await expect(row(page, "OpenRouter")).toContainText("No models selected");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(next).toBeFocused();
  await expect(next).toHaveValue("fake-second");
  await expect(row(page, "OpenAI").getByRole("button", { name: "Save OpenAI API key" })).toBeEnabled();
});

test("leaving during a check still finishes it and reports a refusal", async ({ page }) => {
  const state = await setup(page);
  for (const category of ["ok", "authentication_failed"]) {
    const name = category === "ok" ? "Gemini" : "OpenAI";
    let release!: () => void;
    const gate = new Promise<void>(resolve => { release = resolve; });
    await page.route("**/api/settings/models/list", async route => {
      await gate;
      await route.fulfill({ json: { ok: category === "ok", category, message: "", status_code: null, models: [] } });
    });
    await keyOf(page, name).fill("fake-left-key");
    await keyOf(page, name).press("Enter");
    await expect(row(page, name).getByRole("status")).toHaveText("Verifying…");
    await page.getByRole("link", { name: "General", exact: true }).click();
    await expect(keyOf(page, name)).toHaveCount(0);
    release();
    if (category === "ok") await expect.poll(() => state.keys.length).toBe(1);
    else await expect(page.getByText("Authentication failed. The key was not saved.")).toBeVisible();
    await page.getByRole("link", { name: "Models & connections", exact: true }).click();
  }
  await expect(row(page, "Gemini")).toContainText("Configured");
  await expect(keyOf(page, "OpenAI")).toHaveValue("");
  expect(state.keys).toHaveLength(1);
});

test("replacing a key keeps the old one until the new one is saved", async ({ page }) => {
  const state = await setup(page, { statuses: { deepseek: manual } });
  const deepseek = row(page, "DeepSeek");
  const toggle = deepseek.getByRole("button", { name: "DeepSeek deepseek-flash Configured" });
  await toggle.press("Enter");
  const replace = deepseek.getByRole("button", { name: "Replace key" });
  await replace.click();
  const key = keyOf(page, "DeepSeek");
  await expect(key).toBeFocused();
  await expect(key).toHaveValue("");
  await key.fill("fake-abandoned-key");
  await key.press("Escape");
  await expect(key).toHaveCount(0);
  await expect(replace).toBeFocused();
  expect(state.order).toEqual([]);
  await replace.click();
  await key.fill("fake-new-key");
  await key.press("Enter");
  await expect(toggle).toBeFocused();
  expect(state.keys).toEqual([["deepseek", { mode: "manual", secret: "fake-new-key" }]]);
});

test("models used by a stage stay registered and a failed save keeps the selection", async ({ page }) => {
  const state = await setup(page, { statuses: { deepseek: manual } });
  await row(page, "DeepSeek").getByRole("button", { name: /Configured/ }).click();
  const choose = row(page, "DeepSeek").getByRole("button", { name: "Choose models" });
  await choose.click();
  const dialog = page.getByRole("dialog", { name: "Choose DeepSeek models" });
  await expect(dialog.getByRole("checkbox", { name: "deepseek-flash" })).toBeDisabled();
  await dialog.getByRole("checkbox", { name: "model-a" }).check();
  let fail = true;
  await page.route("**/api/settings", route => route.request().method() === "PUT" && fail
    ? route.fulfill({ status: 503, json: { detail: "Settings unavailable" } }) : route.fallback());
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect(dialog.getByRole("alert")).toContainText("Settings unavailable");
  await expect(dialog.getByRole("checkbox", { name: "model-a" })).toBeChecked();
  fail = false;
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  expect(Object.keys(state.llm().models)).toEqual(["deepseek/deepseek-flash", "deepseek/model-a"]);
  expect(state.listings[0]).toMatchObject({ connection: "deepseek", api_key: null });
});

test("stages left on a provider without a key can be switched together", async ({ page }) => {
  const state = await setup(page);
  const switchStages = page.getByRole("button", { name: "Switch them to gemini-3.6-flash" });
  await expect(keyOf(page, "Gemini")).toBeVisible();
  await expect(page.getByText(/Stages still using/)).toHaveCount(0);
  await keyOf(page, "Gemini").fill("fake-gemini-key");
  await keyOf(page, "Gemini").press("Enter");
  await expect(page.getByText(/Stages still using a provider without an API key: \d+ \(DeepSeek\)/)).toBeVisible();
  await switchStages.click();
  await expect(switchStages).toHaveCount(0);
  await expect.poll(() => [...new Set(Object.values(state.llm().routes).map(route => route.model))])
    .toEqual(["gemini/gemini-3.6-flash"]);
  await expect(row(page, "Gemini").getByRole("button", { name: /Configured/ })).toBeFocused();
});

test("key pages open through the native list of addresses", async ({ page }) => {
  await setup(page, { llm: { providers: {
    deepseek: { kind: "deepseek", base_url: "https://relay.example/v1" },
  } } });
  await row(page, "OpenAI").getByRole("button", { name: "Get a key: OpenAI" }).click();
  await row(page, "Xindu").getByRole("button", { name: "Get a key: Xindu" }).click();
  expect(await page.evaluate(() => (window as unknown as { __OPENED__: unknown[] }).__OPENED__))
    .toEqual([{ provider: "openai" }, { provider: "xindu" }]);
  // A relay issues its own keys.
  await expect(row(page, "DeepSeek").getByRole("button", { name: /Get a key/ })).toHaveCount(0);
});

test("an unreadable key store leaves every row usable while it is read again", async ({ page }) => {
  const state = await setup(page);
  let reads = 0;
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/desktop/credentials", async route => {
    if (++reads === 1) return route.fulfill({ status: 503, json: { detail: "Key store unavailable" } });
    await gate;
    await route.fallback();
  });
  await page.reload();
  await expect(page.getByRole("alert")).toContainText("Key store unavailable");
  const key = keyOf(page, "DeepSeek");
  await key.fill("fake-typed-during-recheck");
  await page.getByRole("button", { name: "Recheck", exact: true }).click();
  await expect.poll(() => reads).toBe(2);
  await expect(key).toHaveValue("fake-typed-during-recheck");
  release();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await key.press("Enter");
  await expect(row(page, "DeepSeek")).toContainText("Configured");
  expect(state.keys).toHaveLength(1);
});

test("several accounts and custom endpoints keep their own rows", async ({ page }) => {
  await setup(page, {
    statuses: {
      deepseek: { ...missing, available: true }, work: { ...manual, storage: "session" },
      local: { ...missing, requires_key: false },
    },
    llm: {
      providers: {
        deepseek: { kind: "deepseek" }, work: { kind: "deepseek" },
        local: { kind: "ollama", base_url: "http://localhost:11434/v1" },
      },
      models: { "deepseek/deepseek-flash": {}, "local/qwen": {} },
    },
  });
  await row(page, "DeepSeek").getByRole("button", { name: /Configured/ }).click();
  await expect(row(page, "DeepSeek").getByRole("status")).toHaveText("Uses the environment variable FAKE_KEY.");
  await row(page, "DeepSeek (work)").getByRole("button", { name: /Configured/ }).click();
  await expect(row(page, "DeepSeek (work)").getByRole("status")).toContainText("Stored for this session only");
  const local = row(page, "local");
  await local.getByRole("button", { name: "local http://localhost:11434/v1" }).click();
  await expect(local.getByRole("listitem")).toHaveText(["qwen"]);
  await expect(local.getByRole("button", { name: "Replace key" })).toHaveCount(0);
  const edit = local.getByRole("button", { name: "Edit provider local" });
  await edit.click();
  await page.getByRole("dialog").getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(edit).toBeFocused();
});

for (const theme of ["light", "dark"]) {
  test(`the list stays within its column in Chinese in ${theme}`, async ({ page }, testInfo) => {
    await page.addInitScript(theme => {
      localStorage.setItem("wenyi.locale", "zh-CN");
      localStorage.setItem("wenyi.theme", theme);
    }, theme);
    await page.setViewportSize({ width: 1200, height: 800 });
    await setup(page, {
      statuses: { deepseek: manual, openrouter: manual, "my-ollama": { ...missing, requires_key: false } },
      llm: {
        providers: {
          deepseek: { kind: "deepseek" }, openrouter: { kind: "openrouter" },
          "my-ollama": { kind: "ollama", base_url: "http://localhost:11434/v1" },
        },
        models: {
          "deepseek/deepseek-flash": {}, "openrouter/anthropic/claude-sonnet-5.5": {},
          "openrouter/google/gemini-3.6-flash": {}, "my-ollama/qwen": {},
        },
      },
    });
    await row(page, "OpenRouter").getByRole("button", { name: /已配置/ }).click();
    const key = page.getByLabel("OpenAI API 密钥", { exact: true });
    await key.fill("fake-visible-length-key");
    const right = async (locator: ReturnType<Page["locator"]>) => {
      const box = (await locator.boundingBox())!;
      return box.x + box.width;
    };
    expect(await right(key)).toBe(await right(page.getByLabel("Gemini API 密钥", { exact: true })));
    expect(await right(key)).toBe(await right(row(page, "DeepSeek").getByRole("button").locator("> svg")));
    await expect.poll(() => page.getByRole("main").evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`connections-${theme}.png`) });
    await row(page, "OpenRouter").getByRole("button", { name: "选择模型" }).click();
    await expect(page.getByRole("dialog").getByRole("checkbox", { name: "model-a" })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`model-picker-${theme}.png`) });
  });
}
