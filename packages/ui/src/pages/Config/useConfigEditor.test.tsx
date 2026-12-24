import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../platform", () => ({
  platform: () => ({ preferences: { get: () => "en", set: () => undefined, subscribe: () => () => undefined } }),
}));
const saveConfig = vi.fn();
vi.mock("../../api", () => ({ api: { saveConfig: (...args: unknown[]) => saveConfig(...args) } }));

import type { ProjectConfig } from "../../model/types";
import { useConfigEditor } from "./useConfigEditor";

const config = (polish: boolean): ProjectConfig => ({
  yaml: `pipeline:\n  polish: ${polish}\n`,
  effective: { pipeline: { polish } },
  routes: [],
  editable: true,
  registered_models: {},
});

function setup(blocked = false) {
  const client = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  const onStored = vi.fn();
  const onFailed = vi.fn();
  const hook = renderHook(({ saved }) => useConfigEditor("p1", saved, { blocked, onStored, onFailed }), {
    wrapper,
    initialProps: { saved: config(false) },
  });
  return { ...hook, onStored, onFailed };
}

describe("useConfigEditor", () => {
  beforeEach(() => saveConfig.mockReset());

  it("saves a structured change at once as JSON", async () => {
    saveConfig.mockResolvedValueOnce(config(true));
    const { result, onStored } = setup();
    act(() => result.current.change({ pipeline: { polish: true } }));
    await waitFor(() => expect(result.current.unsaved).toBe(false));
    expect(saveConfig).toHaveBeenCalledTimes(1);
    expect(JSON.parse(saveConfig.mock.calls[0][1])).toEqual({ pipeline: { polish: true } });
    expect(onStored).toHaveBeenCalledWith(config(true));
    expect(result.current.effective).toEqual({ pipeline: { polish: true } });
  });

  it("saves YAML only on leaving the field, and keeps a rejected document", async () => {
    const rejection = Object.assign(new Error("422"), { status: 422, code: "invalid_configuration", detail: "bad" });
    saveConfig.mockRejectedValueOnce(rejection);
    const { result, onFailed } = setup();
    act(() => result.current.yaml.change("pipeline: [\n"));
    expect(saveConfig).not.toHaveBeenCalled();
    await act(async () => result.current.yaml.leave());
    expect(saveConfig).toHaveBeenCalledWith("p1", "pipeline: [\n");
    expect(result.current.yaml).toMatchObject({ value: "pipeline: [\n", error: rejection, held: true });
    expect(onFailed).toHaveBeenCalledWith(rejection);
  });

  it("does not write while a run owns the project", () => {
    const { result } = setup(true);
    act(() => result.current.change({ pipeline: { polish: true } }));
    expect(saveConfig).not.toHaveBeenCalled();
    expect(result.current.unsaved).toBe(true);
  });
});
