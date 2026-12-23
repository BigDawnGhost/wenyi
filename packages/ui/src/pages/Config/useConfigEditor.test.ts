import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ProjectConfig } from "../../model/types";
import { useConfigEditor } from "./useConfigEditor";

const saveConfig = vi.fn();
vi.mock("../../api", () => ({ api: { saveConfig: (...args: unknown[]) => saveConfig(...args) } }));

const saved: ProjectConfig = {
  yaml: "pipeline:\n  polish: false\n",
  effective: { pipeline: { polish: false } },
  routes: [],
  editable: true,
  registered_models: {},
};

function setup() {
  const onSaved = vi.fn();
  const onFailed = vi.fn();
  const hook = renderHook(() => useConfigEditor("p1", saved, { onSaved, onFailed }));
  return { ...hook, onSaved, onFailed };
}

describe("useConfigEditor", () => {
  beforeEach(() => saveConfig.mockReset());

  it("keeps a rejected YAML draft and reports the failure for retry", async () => {
    const rejection = Object.assign(new Error("422"), { status: 422, code: "invalid_configuration", detail: "bad" });
    saveConfig.mockRejectedValueOnce(rejection);
    const { result, onFailed, onSaved } = setup();

    act(() => result.current.editYaml("pipeline: [\n"));
    expect(result.current.yamlDirty).toBe(true);
    await act(async () => {
      expect(await result.current.save()).toBe(false);
    });

    expect(saveConfig).toHaveBeenCalledWith("p1", "pipeline: [\n");
    expect(result.current.yaml).toBe("pipeline: [\n");
    expect(result.current.failure).toEqual({ error: rejection, fromYaml: true });
    expect(onFailed).toHaveBeenCalledWith(rejection);
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("sends a structured draft as JSON and clears it once saved", async () => {
    const answer = { ...saved, yaml: "pipeline:\n  polish: true\n", effective: { pipeline: { polish: true } } };
    saveConfig.mockResolvedValueOnce(answer);
    const { result, onSaved } = setup();

    act(() => result.current.change({ pipeline: { polish: true } }));
    expect(result.current.formDirty).toBe(true);
    await act(async () => {
      expect(await result.current.save()).toBe(true);
    });

    expect(JSON.parse(saveConfig.mock.calls[0][1])).toEqual({ pipeline: { polish: true } });
    expect(onSaved).toHaveBeenCalledWith(answer);
    expect(result.current.dirty).toBe(false);
    expect(result.current.failure).toBeUndefined();
  });

  it("lets one kind of draft lock the other", () => {
    const { result } = setup();
    act(() => result.current.editYaml("pipeline: {}\n"));
    act(() => result.current.change({ pipeline: { polish: true } }));
    expect(result.current.formDirty).toBe(false);

    act(() => result.current.discard());
    act(() => result.current.change({ pipeline: { polish: true } }));
    act(() => result.current.editYaml("other\n"));
    expect(result.current.yamlDirty).toBe(false);
    expect(result.current.yaml).toBe(saved.yaml);
  });

  it("drops a YAML draft that returns to the saved text", () => {
    const { result } = setup();
    act(() => result.current.editYaml("changed\n"));
    act(() => result.current.editYaml(saved.yaml));
    expect(result.current.dirty).toBe(false);
  });

  it("has nothing to save without a draft", async () => {
    const { result } = setup();
    await act(async () => {
      expect(await result.current.save()).toBe(false);
    });
    expect(saveConfig).not.toHaveBeenCalled();
  });
});
