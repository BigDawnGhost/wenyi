import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { ProjectConfig } from "../../model/types";
import { configurePlatform, type PlatformServices } from "../../platform";
import { ConfigView } from "./ConfigView";

const api = vi.hoisted(() => ({
  getConfig: vi.fn(),
  saveConfig: vi.fn(),
  checkModels: vi.fn(),
  observedConfig: vi.fn(),
}));
const workflow = vi.hoisted(() => ({ busy: false }));

vi.mock("../../api", () => ({ api, EVENT_LIMIT: 1000 }));
// The shared stage-model grid has tests of its own; the page only hands it the routes.
vi.mock("../../components/StageModelGrid/StageModelGrid", () => ({ StageModelGrid: () => null }));
vi.mock("../../hooks/useActiveProject", () => ({ useActiveProjectId: () => "p1" }));
vi.mock("../../hooks/useWorkflow", () => ({
  useWorkflow: () => ({ data: { status: workflow.busy ? "translating" : "completed" }, busy: workflow.busy }),
}));

const route = (operation: string) => ({
  operation,
  profile: "deepseek/deepseek-chat",
  provider: "deepseek",
  provider_kind: "deepseek",
  model: "deepseek-chat",
  endpoint: null,
});

const config: ProjectConfig = {
  yaml: "pipeline:\n  polish: false\n",
  effective: {
    llm: { routes: { "translation.body": { model: "deepseek/deepseek-chat" } } },
    pipeline: { polish: false, review: true, translation_mode: "standard", prompt_genre: "literary" },
    output: {},
  },
  routes: [route("translation.body")],
  editable: true,
  registered_models: {
    "deepseek/deepseek-chat": { provider: "deepseek", model: "deepseek-chat", thinking_levels: [], thinking_value: null },
  },
};

beforeAll(() => {
  configurePlatform({
    preferences: { get: () => "en", set: () => undefined, subscribe: () => () => undefined },
  } as unknown as PlatformServices);
});

beforeEach(() => {
  workflow.busy = false;
  for (const fn of Object.values(api)) fn.mockReset();
  api.getConfig.mockResolvedValue(config);
  api.observedConfig.mockResolvedValue({
    run_initialized: { at: "2026-01-02T03:04:05Z", config: { polish: true } },
    routing_plan: { at: "2026-01-02T03:04:05Z", routes: [route("translation.body")] },
    observed_profiles: [],
    usage_events: 0,
  });
});

function renderView() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ConfigView />
    </QueryClientProvider>,
  );
}

const polishSwitch = () => screen.getByRole("switch", { name: "Polishing" });
const tool = (name: string) => within(screen.getByRole("toolbar")).getByRole("button", { name });

describe("ConfigView", () => {
  it("saves an edited switch as the project document", async () => {
    api.saveConfig.mockResolvedValue({ ...config, effective: { ...config.effective, pipeline: { polish: true } } });
    renderView();
    await screen.findByText(/Precedence: project settings/);
    expect(tool("Save settings")).toHaveAttribute("aria-disabled", "true");

    fireEvent.click(polishSwitch());
    expect(tool("Save settings")).not.toHaveAttribute("aria-disabled");
    fireEvent.click(tool("Save settings"));

    await waitFor(() => expect(api.saveConfig).toHaveBeenCalledTimes(1));
    const [pid, body] = api.saveConfig.mock.calls[0];
    expect(pid).toBe("p1");
    expect(JSON.parse(body).pipeline.polish).toBe(true);
    expect(await screen.findByText("Run configuration snapshot")).toBeInTheDocument();
  });

  it("keeps the edit and explains a rejected configuration", async () => {
    api.saveConfig.mockRejectedValue(
      Object.assign(new Error("422"), { status: 422, code: "invalid_configuration", detail: "pipeline.polish: bad" }),
    );
    renderView();
    await screen.findByText(/Precedence: project settings/);
    fireEvent.click(polishSwitch());
    fireEvent.click(tool("Save settings"));

    expect(await screen.findByText("pipeline.polish: bad")).toBeInTheDocument();
    expect(polishSwitch()).toBeChecked();
    expect(tool("Save settings")).not.toHaveAttribute("aria-disabled");
  });

  it("is read-only while a task runs", async () => {
    workflow.busy = true;
    renderView();
    expect(await screen.findByText(/A task is running for this project/)).toBeInTheDocument();
    expect(polishSwitch()).toBeDisabled();
    expect(screen.getByRole("textbox", { name: "YAML configuration" })).toHaveAttribute("readonly");
    expect(tool("Save settings")).toHaveAttribute("aria-disabled", "true");
  });

  it("lists every operation a passed model check covered", async () => {
    api.checkModels.mockResolvedValue({ valid: true, operations: ["translation.body"] });
    renderView();
    await screen.findByText(/Precedence: project settings/);
    fireEvent.click(tool("Check model connectivity"));

    await waitFor(() => expect(api.checkModels).toHaveBeenCalledWith("p1", "translate"));
    expect(await screen.findByText("Check passed: 1 operations are ready.")).toBeInTheDocument();
    expect(screen.getByText("Passed")).toBeInTheDocument();
  });
});
