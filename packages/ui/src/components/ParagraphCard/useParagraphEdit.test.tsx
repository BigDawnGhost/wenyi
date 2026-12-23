import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../platform", () => ({
  platform: () => ({ preferences: { get: () => "en", set: () => undefined, subscribe: () => () => undefined } }),
}));
vi.mock("../../hooks/useActiveProject", () => ({ useActiveProjectId: () => "p1" }));
vi.mock("../../api", () => ({ api: { editSegment: vi.fn() } }));

import { api } from "../../api";
import { ApiError } from "../../lib/http";
import type { ReaderSegment } from "../../model/types";
import { useParagraphEdit } from "./useParagraphEdit";

const editSegment = vi.mocked(api.editSegment);
const segment = (target: string | null, revision = "r1"): ReaderSegment => ({
  index: 7,
  source: "Source",
  target,
  target_before_polish: null,
  anchor: null,
  kind: "text",
  position: 3,
  revision,
});

function setup(initial: ReaderSegment, onRefresh = vi.fn(async () => undefined)) {
  const client = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  const view = renderHook(({ value }: { value: ReaderSegment }) => useParagraphEdit(2, value, onRefresh), {
    wrapper,
    initialProps: { value: initial },
  });
  return { ...view, onRefresh };
}

describe("useParagraphEdit", () => {
  beforeEach(() => editSegment.mockReset());

  it("sends the saved empty translation as the expected value, not null", async () => {
    editSegment.mockResolvedValue({ ok: true });
    const { result, onRefresh } = setup(segment(""));
    act(() => result.current.begin());
    act(() => result.current.setDraft("新译文"));
    await act(() => result.current.save());
    expect(editSegment).toHaveBeenCalledWith("p1", 2, 7, "新译文", "");
    expect(onRefresh).toHaveBeenCalledWith(7);
  });

  it("keeps the draft on a conflict, reloads the paragraph and blocks saving until the user decides", async () => {
    editSegment.mockRejectedValue(new ApiError({ status: 409, detail: "This paragraph changed" }));
    const { result, rerender, onRefresh } = setup(segment("旧译文"));
    act(() => result.current.begin());
    act(() => result.current.setDraft("我的草稿"));
    await act(() => result.current.save());
    expect(onRefresh).toHaveBeenCalledWith(7);
    expect(result.current.conflict).toBe(true);
    expect(result.current.draft).toBe("我的草稿");

    // The reload brought the server's newer text: the baseline is stale now.
    rerender({ value: segment("别人改的", "r2") });
    expect(result.current.stale).toBe(true);
    act(() => result.current.keepDraft());
    expect(result.current.stale).toBe(false);
    expect(result.current.draft).toBe("我的草稿");

    editSegment.mockResolvedValue({ ok: true });
    await act(() => result.current.save());
    expect(editSegment).toHaveBeenLastCalledWith("p1", 2, 7, "我的草稿", "别人改的");
  });

  it("can drop the draft for the latest saved text", () => {
    const { result, rerender } = setup(segment("旧译文"));
    act(() => result.current.begin());
    act(() => result.current.setDraft("草稿"));
    rerender({ value: segment("新译文", "r2") });
    act(() => result.current.loadLatest());
    expect(result.current.draft).toBe("新译文");
    expect(result.current.dirty).toBe(false);
  });

  it("does not save without a change", async () => {
    const { result } = setup(segment("译文"));
    act(() => result.current.begin());
    await act(() => result.current.save());
    expect(editSegment).not.toHaveBeenCalled();
  });
});
