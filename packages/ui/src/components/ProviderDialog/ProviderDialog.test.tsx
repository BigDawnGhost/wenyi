import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";
import type { GlobalConfig } from "../../model/types";
import { configurePlatform, type PlatformServices } from "../../platform";
import { ProviderDialog } from "./ProviderDialog";

vi.mock("../../api", () => ({ api: { listRemoteModels: vi.fn(), pingDraftModels: vi.fn() } }));

beforeAll(() => {
  // jsdom has no modal dialog; the component only needs the element to exist.
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.setAttribute("open", "");
  };
  configurePlatform({
    preferences: { get: () => "en", set: () => undefined, subscribe: () => () => undefined },
    capabilities: {},
  } as unknown as PlatformServices);
});

const llm = {
  providers: { ds: { kind: "deepseek", base_url: null, api_key_env: null, timeout: 600, max_retries: 4, max_concurrency: null, quota_group: null } },
  models: { "ds/chat": {} },
  routes: { "translation.body": { model: "ds/chat" } },
};

function open(onSave: (changes: unknown) => Promise<GlobalConfig>, connection = { id: "provider1", creating: true }) {
  const opener = document.createElement("button");
  document.body.append(opener);
  const onClose = vi.fn();
  const { unmount } = render(
    <ProviderDialog
      connection={connection}
      llm={llm}
      revision={9}
      kinds={["deepseek", "openai-compatible", "fake"]}
      returnFocus={() => opener}
      onClose={onClose}
      onSave={onSave}
    />,
  );
  return { opener, onClose, unmount };
}

describe("ProviderDialog", () => {
  it("saves a new connection and keeps the form after a failure", async () => {
    const onSave = vi.fn().mockRejectedValueOnce(Object.assign(new Error("x"), { status: 409, code: "settings_conflict" }));
    const { onClose } = open(onSave);
    expect(screen.getByLabelText("Connection name")).toHaveFocus();
    fireEvent.change(screen.getByLabelText("Connection name"), { target: { value: "custom" } });
    fireEvent.change(screen.getByLabelText("Base URL"), { target: { value: "https://api.example.com/v1" } });
    fireEvent.change(screen.getByLabelText("API key environment variable"), { target: { value: "CUSTOM_KEY" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Model 1" }), { target: { value: "m1" } });
    fireEvent.click(screen.getByRole("button", { name: "Save connection" }));

    expect(await screen.findByText(/changed elsewhere/)).toBeInTheDocument();
    const [changes] = onSave.mock.calls[0];
    expect(changes.revision).toBe(9);
    expect(changes.llm.providers.custom).toMatchObject({ kind: "openai-compatible", api_key_env: "CUSTOM_KEY" });
    expect(changes.llm.models).toEqual({ "ds/chat": {}, "custom/m1": {} });
    expect(screen.getByLabelText("Connection name")).toHaveValue("custom");
    expect(onClose).not.toHaveBeenCalled();

    onSave.mockResolvedValueOnce({} as GlobalConfig);
    fireEvent.click(screen.getByRole("button", { name: "Save connection" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it("explains a field error and does not save", () => {
    const onSave = vi.fn();
    open(onSave);
    fireEvent.change(screen.getByLabelText("Connection name"), { target: { value: "ds" } });
    fireEvent.click(screen.getByRole("button", { name: "Save connection" }));
    expect(screen.getByText("This ID already exists.")).toBeInTheDocument();
    expect(screen.getByLabelText("Connection name")).toHaveFocus();
    expect(onSave).not.toHaveBeenCalled();
  });

  it("protects models a stage uses and returns focus on close", () => {
    const { opener, onClose, unmount } = open(vi.fn(), { id: "ds", creating: false });
    expect(screen.getByRole("button", { name: "Remove model 1" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Delete connection" })).toBeDisabled();
    expect(screen.queryByRole("option", { name: "fake" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onClose).toHaveBeenCalled();
    unmount();
    expect(opener).toHaveFocus();
  });
});
