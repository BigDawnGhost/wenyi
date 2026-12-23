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
const saveBar = () => screen.getByRole("region", { name: "Unsaved changes" });

describe("SettingsView", () => {
  it("lists Web connections by the environment variable that holds their key", async () => {
    renderView("providers");
    const list = await screen.findByRole("list", { name: "API connections" });
    expect(within(list).getByText("DS_KEY")).toBeInTheDocument();
    expect(within(list).getByText("1 models")).toBeInTheDocument();
    expect(screen.queryByLabelText(/API key$/i, { selector: "input[type=password]" })).toBeNull();
  });

  it("saves form changes from the save bar against the loaded revision", async () => {
    api.saveGlobalConfig.mockResolvedValue(saved(4, { pipeline: { ...effective.pipeline, polish: false } }));
    renderView("workflow");
    await waitFor(() => expect(polish()).toBeEnabled());
    expect(screen.queryByRole("region", { name: "Unsaved changes" })).toBeNull();

    fireEvent.click(polish());
    expect(saveBar()).toHaveTextContent("1 unsaved changes");
    // The YAML editor and the connection list wait for the form.
    expect(screen.getByRole("textbox", { name: "Global YAML configuration", hidden: true })).toHaveAttribute("readonly");
    expect(screen.getByRole("button", { name: "Add API connection", hidden: true })).toBeDisabled();

    fireEvent.click(within(saveBar()).getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.saveGlobalConfig).toHaveBeenCalledTimes(1));
    const body = api.saveGlobalConfig.mock.calls[0][0];
    expect(body.revision).toBe(3);
    expect(body.default_template).toBe("标准翻译");
    expect(JSON.parse(body.yaml).pipeline.polish).toBe(false);
    await waitFor(() => expect(screen.queryByRole("region", { name: "Unsaved changes" })).toBeNull());
    expect(polish()).not.toBeChecked();
  });

  it("reloads on a revision conflict and keeps the edit for another save", async () => {
    api.saveGlobalConfig.mockRejectedValueOnce(conflict());
    renderView("workflow");
    await waitFor(() => expect(polish()).toBeEnabled());
    api.getGlobalConfig.mockResolvedValue(saved(5, { output: { bilingual_order: "source_first", about_page: false } }));

    fireEvent.click(polish());
    fireEvent.click(within(saveBar()).getByRole("button", { name: "Save settings" }));
    expect(await within(saveBar()).findByRole("alert")).toHaveTextContent(/changed elsewhere/);
    expect(polish()).not.toBeChecked();
    expect(screen.getByRole("switch", { name: /About this translation/, hidden: true })).not.toBeChecked();

    api.saveGlobalConfig.mockResolvedValueOnce(saved(6));
    fireEvent.click(within(saveBar()).getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.saveGlobalConfig).toHaveBeenCalledTimes(2));
    const body = api.saveGlobalConfig.mock.calls[1][0];
    expect(body.revision).toBe(5);
    const document = JSON.parse(body.yaml);
    expect(document.pipeline.polish).toBe(false);
    expect(document.output).toEqual({ bilingual_order: "source_first", about_page: false });
  });

  it("keeps a failed YAML save for retry and blocks the cards meanwhile", async () => {
    api.saveGlobalConfig.mockRejectedValueOnce(Object.assign(new Error("bad"), { status: 422, detail: "Invalid YAML" }));
    renderView("advanced");
    const yaml = await screen.findByRole("textbox", { name: "Global YAML configuration" });
    fireEvent.change(yaml, { target: { value: "pipeline:\n  polish: false\n" } });
    expect(polish(true)).toBeDisabled();

    fireEvent.click(screen.getAllByRole("button", { name: "Save settings" }).at(-1)!);
    expect(await screen.findByText("Invalid YAML")).toBeInTheDocument();
    expect(yaml).toHaveValue("pipeline:\n  polish: false\n");

    fireEvent.click(screen.getByRole("button", { name: "Discard changes" }));
    expect(yaml).toHaveValue("pipeline:\n  polish: true\n");
    expect(polish(true)).toBeEnabled();
  });

  it("shows one section under its own name and keeps unsaved edits across sections", async () => {
    const view = renderView("workflow");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Workflow");
    await waitFor(() => expect(polish()).toBeEnabled());
    fireEvent.click(polish());
    expect(saveBar()).toHaveTextContent("1 unsaved changes");

    view.show("general");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("General");
    expect(screen.queryByRole("switch", { name: "Polish" })).toBeNull();
    expect(saveBar()).toHaveTextContent("1 unsaved changes");

    view.show("workflow");
    expect(polish()).not.toBeChecked();
  });
});
