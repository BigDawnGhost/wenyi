import { act, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createElement, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const host = vi.hoisted(() => {
  class FakeSocket {
    onopen: (() => void) | null = null;
    onmessage: ((event: { data: string }) => void) | null = null;
    onclose: (() => void) | null = null;
    onerror: (() => void) | null = null;
    sent: string[] = [];
    closed = false;
    send(data: string) {
      this.sent.push(data);
    }
    close() {
      if (this.closed) return;
      this.closed = true;
      this.onclose?.();
    }
    emit(frame: unknown) {
      this.onmessage?.({ data: JSON.stringify(frame) });
    }
  }
  const sockets: FakeSocket[] = [];
  const state = { foreground: true };
  const platform = {
    connectProgress: () => {
      const socket = new FakeSocket();
      sockets.push(socket);
      return socket;
    },
    authenticateProgress: (socket: FakeSocket) => socket.send('{"token":""}'),
    progressInterval: (_connected: boolean, fallback: number) => fallback,
    activity: { isForeground: () => state.foreground, subscribe: () => () => {} },
    capabilities: {},
  };
  const api = { getProject: vi.fn(), getWorkflow: vi.fn(), listChapters: vi.fn() };
  return { sockets, state, platform, api };
});

vi.mock("../platform", () => ({ platform: () => host.platform }));
vi.mock("../api", () => ({
  api: host.api,
  isProjectBusy: (status?: string | null) => ["translating", "preparing", "pausing"].includes(status ?? ""),
}));

import { changedTopics, ProgressSubscription, snapshotDiffers, useLiveProgress } from "./useProgress";

function Probe({ pid }: { pid: string }) {
  const live = useLiveProgress(pid);
  return createElement("output", { "data-testid": "live" }, JSON.stringify(live));
}

function mount(pid = "p1") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrap = (children: ReactNode) => createElement(QueryClientProvider, { client }, children);
  const view = render(wrap([createElement(ProgressSubscription, { key: "s", projectId: pid }), createElement(Probe, { key: "p", pid })]));
  return { client, view };
}

const live = () => JSON.parse(screen.getByTestId("live").textContent ?? "{}");
const socket = () => host.sockets[host.sockets.length - 1];

beforeEach(() => {
  host.sockets.length = 0;
  host.state.foreground = true;
  host.api.getProject.mockResolvedValue({ id: "p1", status: "translating", initialized: true });
  host.api.getWorkflow.mockResolvedValue({ run_id: "run-1", status: "running", kind: "translation", stages: [] });
  host.api.listChapters.mockResolvedValue([]);
});
afterEach(() => vi.clearAllMocks());

describe("frame routing", () => {
  it("names the saved topics each frame kind can change", () => {
    expect(changedTopics("progress")).toEqual([]);
    expect(changedTopics("translation")).toEqual(["chapters", "chapter-window", "stats"]);
    expect(changedTopics("term")).toEqual(["terms", "conflicts"]);
    expect(changedTopics("something-new")).toEqual(["workflow"]);
  });

  it("compares a socket snapshot with the saved reads", () => {
    const project = { id: "p1", status: "translating", name: "Book" };
    expect(snapshotDiffers(project, [], { kind: "snapshot", project: { id: "p1", status: "translating" }, chapters: [] })).toBe(false);
    expect(snapshotDiffers(project, [], { kind: "snapshot", project: { id: "p1", status: "done" }, chapters: [] })).toBe(true);
    expect(
      snapshotDiffers(project, [{ index: 0, status: "pending" }], {
        kind: "snapshot",
        project: { id: "p1" },
        chapters: [{ index: 0, status: "done" }],
      }),
    ).toBe(true);
  });
});

describe("ProgressSubscription", () => {
  it("authenticates, keeps the run's frames and drops frames of other projects", async () => {
    mount();
    await waitFor(() => expect(host.api.getWorkflow).toHaveBeenCalled());
    await waitFor(() => expect(host.sockets).toHaveLength(1));
    act(() => socket().onopen?.());
    expect(socket().sent).toEqual(['{"token":""}']);
    // The query cache notifies readers on its own schedule, so live state is awaited.
    await waitFor(() => expect(live().connected).toBe(true));

    act(() => socket().emit({ kind: "translation", project_id: "other", run_id: "run-1", label: "x" }));
    act(() => socket().emit({ kind: "translation", project_id: "p1", run_id: "run-1", label: "Chapter 1", done: 2, total: 9 }));
    await waitFor(() => expect(live().frame).toMatchObject({ label: "Chapter 1", done: 2, total: 9 }));
  });

  it("reconciles saved state when a run ends and keeps its failure", async () => {
    mount();
    await waitFor(() => expect(host.api.listChapters).toHaveBeenCalled());
    act(() => socket().onopen?.());
    const before = host.api.getWorkflow.mock.calls.length;
    act(() => socket().emit({ kind: "error", project_id: "p1", run_id: "run-1", code: "queue_unavailable", message: "down" }));
    await waitFor(() => expect(live().failure).toMatchObject({ run_id: "run-1", code: "queue_unavailable" }));
    await waitFor(() => expect(host.api.getWorkflow.mock.calls.length).toBeGreaterThan(before));

    const project = host.api.getProject.mock.calls.length;
    const chapters = host.api.listChapters.mock.calls.length;
    act(() => socket().emit({ kind: "state", project_id: "p1", run_id: "run-1" }));
    await waitFor(() => {
      expect(host.api.getProject.mock.calls.length).toBeGreaterThan(project);
      expect(host.api.listChapters.mock.calls.length).toBeGreaterThan(chapters);
    });
  });

  it("learns about an unknown run before showing its frames", async () => {
    mount();
    await waitFor(() => expect(host.api.getWorkflow).toHaveBeenCalled());
    act(() => socket().onopen?.());
    const before = host.api.getWorkflow.mock.calls.length;
    act(() => socket().emit({ kind: "translation", project_id: "p1", run_id: "run-2", label: "Chapter 9" }));
    await waitFor(() => expect(host.api.getWorkflow.mock.calls.length).toBeGreaterThan(before));
    expect(live().frame).toBeNull();
  });

  it("ignores frames while the host is in the background", async () => {
    mount();
    await waitFor(() => expect(host.sockets).toHaveLength(1));
    act(() => socket().onopen?.());
    await waitFor(() => expect(live().connected).toBe(true));
    host.state.foreground = false;
    act(() => socket().emit({ kind: "translation", project_id: "p1", run_id: "run-1", label: "Chapter 1" }));
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)));
    expect(live().frame).toBeNull();
    host.state.foreground = true;
    act(() => socket().emit({ kind: "translation", project_id: "p1", run_id: "run-1", label: "Chapter 2" }));
    await waitFor(() => expect(live().frame).toMatchObject({ label: "Chapter 2" }));
  });

  it("reconnects after the socket closes and stops on unmount", async () => {
    const { view } = mount();
    await waitFor(() => expect(host.sockets).toHaveLength(1));
    act(() => socket().onopen?.());
    await waitFor(() => expect(live().connected).toBe(true));
    act(() => socket().close());
    await waitFor(() => expect(live().connected).toBe(false));
    await waitFor(() => expect(host.sockets).toHaveLength(2), { timeout: 2000 });
    const last = socket();
    view.unmount();
    expect(last.closed).toBe(true);
  });
});
