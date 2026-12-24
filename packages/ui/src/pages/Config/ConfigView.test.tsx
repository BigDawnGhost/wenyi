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
  it("saves a switch as soon as it changes", async () => {
    api.saveConfig.mockResolvedValue({ ...config, effective: { ...config.effective, pipeline: { polish: true } } });
    renderView();
    await screen.findByText(/Changes here pin this project/);
    fireEvent.click(polishSwitch());

    await waitFor(() => expect(api.saveConfig).toHaveBeenCalledTimes(1));
    const [pid, body] = api.saveConfig.mock.calls[0];
    expect(pid).toBe("p1");
    expect(JSON.parse(body).pipeline.polish).toBe(true);
    await waitFor(() => expect(tool("Check model connectivity")).not.toHaveAttribute("aria-disabled"));
    expect(polishSwitch()).toBeChecked();
  });

  it("sends changes made during a save after it, one write at a time", async () => {
    let answer: (value: ProjectConfig) => void = () => undefined;
    api.saveConfig.mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
    api.saveConfig.mockImplementation(async (_pid: string, body: string) => ({ ...config, effective: JSON.parse(body) }));
    renderView();
    await screen.findByText(/Changes here pin this project/);
    fireEvent.click(polishSwitch());
    fireEvent.click(screen.getByRole("switch", { name: "Whole-book review" }));
    expect(api.saveConfig).toHaveBeenCalledTimes(1);

    answer({ ...config, effective: JSON.parse(api.saveConfig.mock.calls[0][1]) });
    await waitFor(() => expect(api.saveConfig).toHaveBeenCalledTimes(2));
    expect(JSON.parse(api.saveConfig.mock.calls[1][1]).pipeline).toMatchObject({ polish: true, review: false });
  });

  it("keeps a rejected change with the reason until it is retried or discarded", async () => {
    api.saveConfig.mockRejectedValue(
      Object.assign(new Error("422"), { status: 422, code: "invalid_configuration", detail: "pipeline.polish: bad" }),
    );
    renderView();
    await screen.findByText(/Changes here pin this project/);
    fireEvent.click(polishSwitch());

    expect(await screen.findByText("pipeline.polish: bad")).toBeInTheDocument();
    expect(polishSwitch()).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(api.saveConfig).toHaveBeenCalledTimes(2));
    fireEvent.click(await screen.findByRole("button", { name: "Discard my edit" }));
    expect(polishSwitch()).not.toBeChecked();
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
  });

  it("is read-only while a task runs", async () => {
    workflow.busy = true;
    renderView();
    expect(await screen.findByText(/A task is running for this project/)).toBeInTheDocument();
    expect(polishSwitch()).toBeDisabled();
    expect(screen.getByRole("textbox", { name: "YAML configuration" })).toHaveAttribute("readonly");
  });

  it("lists every operation a passed model check covered", async () => {
    api.checkModels.mockResolvedValue({ valid: true, operations: ["translation.body"] });
    renderView();
    await screen.findByText(/Changes here pin this project/);
    fireEvent.click(tool("Check model connectivity"));

    await waitFor(() => expect(api.checkModels).toHaveBeenCalledWith("p1", "translate"));
    expect(await screen.findByText("Check passed: 1 operations are ready.")).toBeInTheDocument();
    expect(screen.getByText("Passed")).toBeInTheDocument();
  });
});
