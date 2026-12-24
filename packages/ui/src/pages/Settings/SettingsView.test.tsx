import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { Capabilities, GlobalConfig } from "../../model/types";
import { configurePlatform, type PlatformServices } from "../../platform";
import type { SettingsSectionId } from "../../hooks/useRoute";
import { SettingsView } from "./SettingsView";

const api = vi.hoisted(() => ({
  getGlobalConfig: vi.fn(),
  saveGlobalConfig: vi.fn(),
  capabilities: vi.fn(),
  listRemoteModels: vi.fn(),
  pingDraftModels: vi.fn(),
}));
vi.mock("../../api", () => ({ api }));

const effective = {
  language: { source: "auto", target: "zh" },
  llm: {
    preset: null,
    providers: { ds: { kind: "deepseek", base_url: null, api_key_env: "DS_KEY", timeout: 600, max_retries: 4, max_concurrency: null, quota_group: null } },
    models: { "ds/chat": {} },
    routes: { "translation.body": { model: "ds/chat", fallbacks: [], thinking: null } },
  },
  pipeline: { polish: true, review: true, review_fix_max_rounds: 2, pdf_backend: "mineru" },
  output: { bilingual_order: "target_first", about_page: true },
};
const saved = (revision: number, patch: Record<string, unknown> = {}): GlobalConfig => ({
  yaml: "pipeline:\n  polish: true\n",
  effective: { ...effective, ...patch },
  default_template: "标准翻译",
  revision,
  registered_models: { "ds/chat": { provider: "ds", model: "chat", thinking_levels: [], thinking_value: null } },
});
const capabilities: Capabilities = {
  languages: [],
  input_formats: [],
  output_formats: [],
  pdf: { backends: ["mineru", "babeldoc"], export_backends: [] },
  providers: ["deepseek", "openai-compatible"],
  default_models: {},
  operations: [{ id: "translation.body", description: "", workflows: [], flags: [], review: false, resumable_conversation: false, protocol_version: 1 }],
};
const conflict = () => Object.assign(new Error("conflict"), { status: 409, code: "settings_conflict" });

beforeAll(() => {
  configurePlatform({
    preferences: { get: () => "en", set: () => undefined, subscribe: () => () => undefined },
    capabilities: {},
  } as unknown as PlatformServices);
});

beforeEach(() => {
  for (const fn of Object.values(api)) fn.mockReset();
  api.getGlobalConfig.mockResolvedValue(saved(3));
  api.capabilities.mockResolvedValue(capabilities);
});

function renderView(section: SettingsSectionId = "general") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = (current: SettingsSectionId) => (
    <QueryClientProvider client={client}>
      <SettingsView section={current} />
    </QueryClientProvider>
  );
  const result = render(view(section));
  return { ...result, show: (next: SettingsSectionId) => result.rerender(view(next)) };
}

// Controls in a section other than the open one stay mounted but hidden.
const polish = (hidden = false) => screen.getByRole("switch", { name: "Polish", hidden });

describe("SettingsView", () => {
  it("lists Web connections by the environment variable that holds their key", async () => {
    renderView("providers");
    const list = await screen.findByRole("list", { name: "API connections" });
    expect(within(list).getByText("DS_KEY")).toBeInTheDocument();
    expect(within(list).getByText("1 models")).toBeInTheDocument();
    expect(screen.queryByLabelText(/API key$/i, { selector: "input[type=password]" })).toBeNull();
  });

  it("saves a change at once against the loaded revision", async () => {
    api.saveGlobalConfig.mockResolvedValue(saved(4, { pipeline: { ...effective.pipeline, polish: false } }));
    renderView("workflow");
    await waitFor(() => expect(polish()).toBeEnabled());
    fireEvent.click(polish());
    // The YAML editor and the connection list wait for the write; the switch itself does not.
    expect(screen.getByRole("textbox", { name: "Global YAML configuration", hidden: true })).toHaveAttribute("readonly");
    expect(screen.getByRole("button", { name: "Add API connection", hidden: true })).toBeDisabled();
    expect(polish()).toBeEnabled();

    await waitFor(() => expect(screen.getByRole("button", { name: "Add API connection", hidden: true })).toBeEnabled());
    expect(api.saveGlobalConfig).toHaveBeenCalledTimes(1);
    const body = api.saveGlobalConfig.mock.calls[0][0];
    expect(body.revision).toBe(3);
    expect(body.default_template).toBe("标准翻译");
    expect(JSON.parse(body.yaml).pipeline.polish).toBe(false);
    expect(polish()).not.toBeChecked();
  });

  it("builds a following change on the revision of the one before", async () => {
    let answer: (value: GlobalConfig) => void = () => undefined;
    api.saveGlobalConfig.mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
    renderView("workflow");
    await waitFor(() => expect(polish()).toBeEnabled());
    fireEvent.click(polish());
    fireEvent.click(polish());
    fireEvent.click(screen.getByRole("switch", { name: "Whole-book review" }));
    expect(api.saveGlobalConfig).toHaveBeenCalledTimes(1);

    api.saveGlobalConfig.mockResolvedValue(saved(5, { pipeline: { ...effective.pipeline, review: false } }));
    answer(saved(4, { pipeline: { ...effective.pipeline, polish: false } }));
    await waitFor(() => expect(api.saveGlobalConfig).toHaveBeenCalledTimes(2));
    const body = api.saveGlobalConfig.mock.calls[1][0];
    expect(body.revision).toBe(4);
    expect(JSON.parse(body.yaml).pipeline).toMatchObject({ polish: true, review: false });
  });

  it("lays a change over settings saved elsewhere without asking", async () => {
    api.saveGlobalConfig.mockRejectedValueOnce(conflict()).mockResolvedValueOnce(saved(6));
    renderView("workflow");
    await waitFor(() => expect(polish()).toBeEnabled());
    api.getGlobalConfig.mockResolvedValue(saved(5, { output: { bilingual_order: "source_first", about_page: false } }));
    fireEvent.click(polish());

    await waitFor(() => expect(api.saveGlobalConfig).toHaveBeenCalledTimes(2));
    const body = api.saveGlobalConfig.mock.calls[1][0];
    expect(body.revision).toBe(5);
    const document = JSON.parse(body.yaml);
    expect(document.pipeline.polish).toBe(false);
    expect(document.output).toEqual({ bilingual_order: "source_first", about_page: false });
  });

  it("asks when the same setting got another value elsewhere", async () => {
    api.saveGlobalConfig.mockRejectedValueOnce(conflict());
    renderView("workflow");
    const rounds = await screen.findByRole("combobox", { name: "Review revision rounds" });
    api.getGlobalConfig.mockResolvedValue(saved(5, { pipeline: { ...effective.pipeline, review_fix_max_rounds: 4 } }));
    fireEvent.click(rounds);
    fireEvent.click(await screen.findByRole("option", { name: "1" }));

    const keep = await screen.findByRole("button", { name: "Use my edit" });
    expect(rounds).toHaveTextContent("1");
    expect(api.saveGlobalConfig).toHaveBeenCalledTimes(1);
    api.saveGlobalConfig.mockResolvedValueOnce(saved(6, { pipeline: { ...effective.pipeline, review_fix_max_rounds: 1 } }));
    fireEvent.click(keep);
    await waitFor(() => expect(api.saveGlobalConfig).toHaveBeenCalledTimes(2));
    expect(api.saveGlobalConfig.mock.calls[1][0].revision).toBe(5);
  });

  it("saves YAML on leaving the field, keeps a refused document and blocks the cards meanwhile", async () => {
    api.saveGlobalConfig.mockRejectedValueOnce(Object.assign(new Error("bad"), { status: 422, detail: "Invalid YAML" }));
    const view = renderView("advanced");
    const yaml = await screen.findByRole("textbox", { name: "Global YAML configuration" });
    fireEvent.change(yaml, { target: { value: "pipeline: [" } });
    expect(polish(true)).toBeDisabled();
    expect(api.saveGlobalConfig).not.toHaveBeenCalled();
    fireEvent.blur(yaml);
    expect(await screen.findByText("Not saved: Invalid YAML")).toBeInTheDocument();
    expect(yaml).toHaveValue("pipeline: [");

    view.show("workflow");
    expect(screen.getByRole("link", { name: "Open Advanced" })).toHaveAttribute("href", "#/settings/advanced");
    view.show("advanced");
    fireEvent.click(screen.getByRole("button", { name: "Discard my edit" }));
    expect(yaml).toHaveValue("pipeline:\n  polish: true\n");
    expect(yaml).toHaveFocus();
    expect(polish(true)).toBeEnabled();
  });

  it("finishes a save after the page is left and keeps one that failed for the next visit", async () => {
    let refuse: (error: unknown) => void = () => undefined;
    api.saveGlobalConfig.mockImplementationOnce(() => new Promise((_resolve, reject) => (refuse = reject)));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const page = <QueryClientProvider client={client}><SettingsView section="workflow" /></QueryClientProvider>;
    const first = render(page);
    await waitFor(() => expect(polish()).toBeEnabled());
    fireEvent.click(polish());
    first.unmount();
    refuse(Object.assign(new Error("500"), { status: 500, detail: "disk full" }));

    render(page);
    expect(await screen.findByText("Not saved: disk full")).toBeInTheDocument();
    expect(polish()).not.toBeChecked();
  });

  it("shows one section under its own name", async () => {
    const view = renderView("workflow");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Workflow");
    await waitFor(() => expect(polish()).toBeEnabled());
    view.show("general");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("General");
    expect(screen.queryByRole("switch", { name: "Polish" })).toBeNull();
  });
});
