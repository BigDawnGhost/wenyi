import { useState, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../lib/http";
import type { ReaderSegment } from "../../model/types";
import { configurePlatform, type PlatformServices } from "../../platform";
import { ParagraphCard } from "./ParagraphCard";

const api = vi.hoisted(() => ({ editSegment: vi.fn(), segmentHistory: vi.fn(), precisionDrafts: vi.fn() }));
vi.mock("../../api", () => ({ api }));
vi.mock("../../hooks/useActiveProject", () => ({ useActiveProjectId: () => "p1" }));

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

beforeAll(() => {
  configurePlatform({
    preferences: { get: () => "en", set: () => undefined, subscribe: () => () => undefined },
  } as unknown as PlatformServices);
});

let client: QueryClient;
beforeEach(() => {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  for (const fn of Object.values(api)) fn.mockReset();
  api.segmentHistory.mockResolvedValue([]);
});

/** One card over a server that holds `stored`; a refresh shows what the server has. */
function Reader({ stored }: { stored: { target: string | null } }) {
  const [open, setOpen] = useState(false);
  const [target, setTarget] = useState(stored.target);
  return (
    <ParagraphCard
      chapterIndex={2}
      segment={segment(target, target ?? "none")}
      total={9}
      issues={[]}
      open={open}
      onToggle={() => setOpen((value) => !value)}
      editBlock={null}
      inspectable
      onRefresh={async () => setTarget(stored.target)}
    />
  );
}
const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;

const toggle = () => fireEvent.click(screen.getByRole("button", { name: "Paragraph 4: show or hide actions" }));
const openEditor = () => {
  toggle();
  fireEvent.click(screen.getByRole("button", { name: "Edit translation" }));
};
const field = () => screen.getByRole("textbox", { name: "Translation" });
const type = (value: string) => fireEvent.change(field(), { target: { value } });

describe("ParagraphCard editing", () => {
  it("saves on leaving the field, with the saved empty translation as the expected value", async () => {
    const stored = { target: "" };
    api.editSegment.mockImplementation(async (_pid, _ci, _si, target) => {
      stored.target = target;
      return { ok: true };
    });
    render(<Reader stored={stored} />, { wrapper });
    openEditor();
    fireEvent.blur(field());
    expect(api.editSegment).not.toHaveBeenCalled();

    type("新译文");
    expect(api.editSegment).not.toHaveBeenCalled();
    fireEvent.blur(field());
    expect(api.editSegment).toHaveBeenCalledExactlyOnceWith("p1", 2, 7, "新译文", "");
    expect(await screen.findByText("Saved")).toBeInTheDocument();
    expect(field()).toHaveValue("新译文");
  });

  it("saves when the card is closed", async () => {
    api.editSegment.mockResolvedValue({ ok: true });
    render(<Reader stored={{ target: "旧译文" }} />, { wrapper });
    openEditor();
    type("新译文");
    toggle();
    await waitFor(() => expect(api.editSegment).toHaveBeenCalledExactlyOnceWith("p1", 2, 7, "新译文", "旧译文"));
  });

  it("offers both texts when the paragraph changed elsewhere", async () => {
    const stored = { target: "旧译文" };
    api.editSegment.mockImplementationOnce(async () => {
      stored.target = "别人改的";
      throw new ApiError({ status: 409, detail: "This paragraph changed" });
    });
    render(<Reader stored={stored} />, { wrapper });
    openEditor();
    type("我的修改");
    fireEvent.blur(field());
    const keep = await screen.findByRole("button", { name: "Use my edit" });
    expect(keep.closest(".notice")).toHaveTextContent("别人改的");
    expect(field()).toHaveValue("我的修改");

    api.editSegment.mockResolvedValue({ ok: true });
    fireEvent.click(keep);
    await waitFor(() => expect(api.editSegment).toHaveBeenLastCalledWith("p1", 2, 7, "我的修改", "别人改的"));
    expect(field()).toHaveFocus();
  });

  it("marks a closed paragraph whose edit was not saved and opens it for a retry", async () => {
    const stored = { target: "旧译文" };
    api.editSegment.mockRejectedValueOnce(new ApiError({ status: 500, detail: "disk full" }));
    const { unmount } = render(<Reader stored={stored} />, { wrapper });
    openEditor();
    type("新译文");
    await act(async () => toggle());
    // Leaving the chapter and coming back finds the edit again.
    unmount();
    render(<Reader stored={stored} />, { wrapper });
    fireEvent.click(await screen.findByRole("button", { name: /not saved yet/ }));
    expect(field()).toHaveValue("新译文");
    expect(screen.getByRole("alert")).toHaveTextContent("Not saved: disk full");

    api.editSegment.mockResolvedValue({ ok: true });
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
    expect(api.editSegment).toHaveBeenLastCalledWith("p1", 2, 7, "新译文", "旧译文");
  });

  it("puts an earlier version into the editor, where it saves like any edit", async () => {
    api.segmentHistory.mockResolvedValue([
      { id: "r2", kind: "manual", before: "初译", after: "旧译文", created_at: "2026-10-05T10:00:00Z" },
      { id: "r1", kind: "translation", before: null, after: "初译", created_at: "2026-10-05T09:00:00Z" },
    ]);
    api.editSegment.mockResolvedValue({ ok: true });
    render(<Reader stored={{ target: "旧译文" }} />, { wrapper });
    toggle();
    fireEvent.click((await screen.findAllByRole("button", { name: "Use this version" })).at(-1)!);
    expect(field()).toHaveValue("初译");
    toggle();
    await waitFor(() => expect(api.editSegment).toHaveBeenCalledExactlyOnceWith("p1", 2, 7, "初译", "旧译文"));
  });
});
