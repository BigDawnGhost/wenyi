import { describe, expect, it } from "vitest";
import { deleteConnection, numbersOf, providerChanges, providerDocument, rowsFor, withKind, type ProviderForm } from "./providerForm";

const provider = { kind: "openai-compatible", base_url: "https://api.example.com/v1", api_key_env: "EXAMPLE_KEY", timeout: 600, max_retries: 4, max_concurrency: null, quota_group: null };
const llm = {
  preset: "deepseek",
  providers: { ex: provider, ds: { kind: "deepseek" } },
  models: { "ex/m1": { options: { a: 1 } }, "ds/chat": {} },
  routes: { "translation.body": { model: "ex/m1" } },
};

const form = (patch: Partial<ProviderForm> = {}): ProviderForm => ({
  llm,
  revision: 7,
  id: "ex",
  creating: false,
  name: "ex",
  provider,
  numbers: numbersOf(provider),
  rows: rowsFor(llm, "ex"),
  ...patch,
});

describe("provider form", () => {
  it("writes nothing when the connection is unchanged", () => {
    expect(providerChanges(form())).toEqual({});
  });

  it("creates a connection and keeps other connections' models", () => {
    const { changes, error } = providerChanges(
      form({ id: "provider1", creating: true, name: "new", provider: { kind: "deepseek" }, numbers: numbersOf({}), rows: [{ key: 0, model: " chat-2 ", params: {} }] }),
    );
    expect(error).toBeUndefined();
    expect(changes?.revision).toBe(7);
    expect(changes?.provider).toBeUndefined();
    expect(changes?.llm.preset).toBeNull();
    expect(Object.keys(changes?.llm.providers as object)).toEqual(["ex", "ds", "new"]);
    expect(changes?.llm.models).toEqual({ "ex/m1": { options: { a: 1 } }, "ds/chat": {}, "new/chat-2": {} });
  });

  it("renames a connection and its models together", () => {
    const rows = rowsFor(llm, "ex").map((row) => ({ ...row, model: "m2" }));
    const { changes } = providerChanges(form({ name: "renamed", rows }));
    expect(changes?.provider).toEqual({ from: "ex", to: "renamed" });
    expect(changes?.models).toEqual({ "ex/m1": "renamed/m2" });
    expect(Object.keys(changes?.llm.providers as object)).toEqual(["ds", "renamed"]);
    expect(changes?.llm.models).toEqual({ "ds/chat": {}, "renamed/m2": { options: { a: 1 } } });
  });

  it("reports the field that blocks saving", () => {
    expect(providerChanges(form({ name: "9bad" })).error?.field).toBe("provider-name");
    expect(providerChanges(form({ name: "ds" })).error?.message).toBe("registry.duplicateId");
    expect(providerChanges(form({ rows: [{ key: 3, model: "  ", params: {} }] })).error?.field).toBe("model-3");
    const twice = [{ key: 1, model: "m", params: {} }, { key: 2, model: "m", params: {} }];
    expect(providerChanges(form({ rows: twice })).error).toEqual({ field: "model-2", message: "providerSettings.duplicateModel", values: { ref: "ex/m" } });
    expect(providerChanges(form({ provider: { ...provider, base_url: null } })).error?.field).toBe("provider-base-url");
    expect(providerChanges(form({ numbers: { timeout: "-1", max_retries: "4", max_concurrency: "" } })).error?.field).toBe("provider-timeout");
  });

  it("turns typed numbers into connection fields", () => {
    expect(providerDocument({ kind: "x" }, { timeout: "", max_retries: "2", max_concurrency: "" }).provider).toEqual({ kind: "x", max_retries: 2, max_concurrency: null });
    expect(providerDocument({ kind: "x" }, { timeout: "1.5", max_retries: "1.5", max_concurrency: "3" }).error?.field).toBe("provider-max_retries");
    expect(providerDocument({ kind: "x" }, { timeout: "abc", max_retries: "", max_concurrency: "0" }, true).provider).toEqual({ kind: "x" });
  });

  it("resets kind-specific fields when the kind changes", () => {
    expect(withKind(provider, "deepseek")).toEqual({ kind: "deepseek", base_url: null, api_key_env: null, timeout: 600, max_retries: 4, max_concurrency: null, quota_group: null });
  });

  it("deletes a connection with its models", () => {
    const changes = deleteConnection(llm, "ex", 7);
    expect(changes.llm.providers).toEqual({ ds: { kind: "deepseek" } });
    expect(changes.llm.models).toEqual({ "ds/chat": {} });
    expect(changes.models).toEqual({});
  });
});
