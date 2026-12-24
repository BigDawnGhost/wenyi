import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../platform", () => ({
  platform: () => ({ preferences: { get: () => "en", set: () => undefined, subscribe: () => () => undefined } }),
}));
vi.mock("../components/Toast/Toast", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

import { toast } from "../components/Toast/Toast";
import { ApiError } from "../lib/http";
import { SaveConflict, forgetDrafts, useAutosave, useUnsavedGuard, type AutosaveOptions } from "./useAutosave";

/** A server that holds one text; `answer` settles the oldest pending write. */
function server(initial: string) {
  const state = { saved: initial };
  const pending: { draft: string; base: string; settle: (error?: unknown) => Promise<void> }[] = [];
  const save = vi.fn((draft: string, base: string) =>
    new Promise<string>((resolve, reject) => {
      pending.push({
        draft,
        base,
        settle: (error) =>
          act(async () => {
            if (error === undefined) {
              state.saved = draft;
              resolve(draft);
            } else reject(error);
          }),
      });
    }));
  return { state, save, answer: (error?: unknown) => pending.shift()!.settle(error) };
}

let client: QueryClient;
const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;

function mount(remote: ReturnType<typeof server>, options: Partial<AutosaveOptions<string>> = {}) {
  return renderHook(
    (props: Partial<AutosaveOptions<string>>) =>
      useAutosave<string>({ key: ["test", "p1", 0], saved: remote.state.saved, save: remote.save, pause: 1000, label: "Paragraph 1", ...options, ...props }),
    { wrapper, initialProps: {} },
  );
}

describe("useAutosave", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.mocked(toast.error).mockReset();
    client = new QueryClient();
  });
  afterEach(() => vi.useRealTimers());

  it("saves once typing stops and settles on the saved value", async () => {
    const remote = server("old");
    const { result, rerender } = mount(remote);
    act(() => result.current.change("n"));
    act(() => vi.advanceTimersByTime(900));
    act(() => result.current.change("new"));
    act(() => vi.advanceTimersByTime(900));
    expect(remote.save).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(100));
    expect(remote.save).toHaveBeenCalledExactlyOnceWith("new", "old");
    expect(result.current.saving).toBe(true);

    await remote.answer();
    // The page's own data may still be the old one; the field must not jump back to it.
    expect(result.current).toMatchObject({ value: "new", unsaved: false, saved: true, conflict: false });
    rerender({});
    expect(result.current.value).toBe("new");
  });

  it("saves at once on leaving, and says nothing when nothing changed", async () => {
    const remote = server("old");
    const { result } = mount(remote);
    act(() => result.current.leave());
    act(() => result.current.change("new"));
    act(() => result.current.change("old"));
    act(() => result.current.leave());
    expect(remote.save).not.toHaveBeenCalled();
    act(() => result.current.change("new"));
    act(() => result.current.leave());
    expect(remote.save).toHaveBeenCalledTimes(1);
  });

  it("keeps typing during a write and saves the rest against the new value", async () => {
    const remote = server("old");
    const { result, rerender } = mount(remote);
    act(() => result.current.change("one"));
    act(() => result.current.leave());
    act(() => result.current.change("one two"));
    act(() => vi.advanceTimersByTime(5000));
    expect(remote.save).toHaveBeenCalledTimes(1);
    await remote.answer();
    rerender({});
    expect(result.current).toMatchObject({ value: "one two", unsaved: true, conflict: false });
    act(() => vi.advanceTimersByTime(1000));
    expect(remote.save).toHaveBeenLastCalledWith("one two", "one");
  });

  it("finishes writing after the editor is gone, including what was typed meanwhile", async () => {
    const remote = server("old");
    const { result, unmount } = mount(remote);
    act(() => result.current.change("one"));
    act(() => result.current.leave());
    act(() => result.current.change("one two"));
    unmount();
    await remote.answer();
    expect(remote.save).toHaveBeenLastCalledWith("one two", "one");
    await remote.answer();
    expect(remote.state.saved).toBe("one two");
    expect(mount(remote).result.current).toMatchObject({ value: "one two", unsaved: false });
  });

  it("saves what was typed when the editor goes away", () => {
    const remote = server("old");
    const { result, unmount } = mount(remote);
    act(() => result.current.change("new"));
    unmount();
    expect(remote.save).toHaveBeenCalledExactlyOnceWith("new", "old");
  });

  it("keeps a failed edit without retrying by itself", async () => {
    const remote = server("old");
    const { result } = mount(remote);
    act(() => result.current.change("new"));
    act(() => result.current.leave());
    await remote.answer(new Error("offline"));
    expect(result.current).toMatchObject({ value: "new", unsaved: true, held: true });
    act(() => result.current.leave());
    act(() => vi.advanceTimersByTime(60_000));
    expect(remote.save).toHaveBeenCalledTimes(1);
    act(() => result.current.save());
    await remote.answer();
    expect(result.current).toMatchObject({ value: "new", unsaved: false, held: false });
  });

  it("reports a save that fails after leaving and shows the edit again on return", async () => {
    const remote = server("old");
    const { result, unmount } = mount(remote);
    act(() => result.current.change("new"));
    unmount();
    await remote.answer(new Error("offline"));
    expect(toast.error).toHaveBeenCalledWith("Paragraph 1 was not saved, but your edit is kept: offline");

    const back = mount(remote).result;
    expect(back.current).toMatchObject({ value: "new", unsaved: true, held: true });
    act(() => back.current.discard());
    expect(back.current).toMatchObject({ value: "old", unsaved: false, held: false });
  });

  it("waits while a run owns the project, then saves", async () => {
    const remote = server("old");
    const { result, rerender } = mount(remote);
    act(() => result.current.change("new"));
    act(() => result.current.leave());
    await remote.answer(new ApiError({ status: 409, code: "project_busy", detail: "busy" }));
    rerender({ blocked: true });
    act(() => vi.advanceTimersByTime(60_000));
    expect(remote.save).toHaveBeenCalledTimes(1);
    rerender({ blocked: false });
    act(() => vi.advanceTimersByTime(3_000));
    expect(remote.save).toHaveBeenCalledTimes(2);
  });

  it("stops on a value changed elsewhere until the person chooses", async () => {
    const remote = server("old");
    const { result, rerender } = mount(remote);
    act(() => result.current.change("mine"));
    rerender({ saved: "theirs" });
    expect(result.current).toMatchObject({ value: "mine", conflict: true });
    act(() => vi.advanceTimersByTime(60_000));
    act(() => result.current.leave());
    expect(remote.save).not.toHaveBeenCalled();
    act(() => result.current.keep());
    expect(remote.save).toHaveBeenCalledExactlyOnceWith("mine", "theirs");
  });

  it("can take the value changed elsewhere", () => {
    const remote = server("old");
    const { result, rerender } = mount(remote);
    act(() => result.current.change("mine"));
    rerender({ saved: "theirs" });
    act(() => result.current.discard());
    expect(result.current).toMatchObject({ value: "theirs", conflict: false, unsaved: false });
  });

  it("holds the draft when the server refuses it as outdated", async () => {
    const remote = server("old");
    const { result } = mount(remote);
    act(() => result.current.change("mine"));
    act(() => result.current.leave());
    await remote.answer(new SaveConflict());
    expect(result.current).toMatchObject({ value: "mine", conflict: true, error: undefined });
  });

  it("lays independent changes over a newer value and saves again", async () => {
    const remote = server("old");
    const merge = (base: string, draft: string, latest: string) => (latest === base ? draft : `${latest}+${draft}`);
    const { result } = mount(remote, { merge });
    act(() => result.current.change("mine"));
    act(() => result.current.leave());
    await remote.answer(new SaveConflict("theirs"));
    expect(remote.save).toHaveBeenLastCalledWith("theirs+mine", "theirs");
    await remote.answer();
    expect(result.current).toMatchObject({ value: "theirs+mine", unsaved: false });
  });

  it("does not compare a kept draft with data that is still loading", async () => {
    const remote = server("old");
    const first = mount(remote);
    act(() => first.result.current.change("new"));
    first.unmount();
    await remote.answer(new Error("offline"));
    const { result, rerender } = mount(remote, { saved: "", loaded: false });
    expect(result.current).toMatchObject({ value: "new", conflict: false });
    rerender({ saved: "old", loaded: true });
    expect(result.current).toMatchObject({ value: "new", conflict: false });
  });

  it("saves and asks before the window closes while an edit is open", async () => {
    const remote = server("old");
    renderHook(() => useUnsavedGuard(), { wrapper });
    const { result } = mount(remote);
    const close = () => {
      const event = new Event("beforeunload", { cancelable: true });
      act(() => void window.dispatchEvent(event));
      return event.defaultPrevented;
    };
    expect(close()).toBe(false);
    act(() => result.current.change("new"));
    expect(close()).toBe(true);
    expect(remote.save).toHaveBeenCalledTimes(1);
    await remote.answer();
    expect(close()).toBe(false);
  });

  it("forgets the drafts of a deleted project only", () => {
    const remote = server("old");
    const { result } = mount(remote);
    act(() => result.current.change("new"));
    act(() => forgetDrafts(client, "p2"));
    expect(result.current.value).toBe("new");
    act(() => forgetDrafts(client, "p1"));
    expect(result.current).toMatchObject({ value: "old", unsaved: false });
  });
});
