import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../platform", () => ({
  platform: () => ({
    preferences: { get: () => "en", set: () => undefined, subscribe: () => () => undefined },
    activity: { isForeground: () => true, subscribe: () => () => undefined },
    progressInterval: (_connected: boolean, fallback: number) => fallback,
  }),
}));
vi.mock("../../hooks/useActiveProject", () => ({ useActiveProjectId: () => "p1" }));
vi.mock("../../api", () => ({
  api: { chapterWindow: vi.fn(), chapterUpdates: vi.fn(), segmentHistory: vi.fn(), precisionDrafts: vi.fn(), editSegment: vi.fn() },
}));

import { api } from "../../api";
import type { ChapterWindow, ReaderSegment } from "../../model/types";
import { ChapterReader } from "./ChapterReader";

const segment = (position: number, target: string | null): ReaderSegment => ({
  index: position + 100,
  source: `Source ${position}`,
  target,
  target_before_polish: null,
  anchor: null,
  kind: "text",
  position,
  revision: `r${position}`,
});
const TOTAL = 70;
const windowAt = (offset: number): ChapterWindow => ({
  index: 1,
  title: "One",
  title_translated: null,
  total: TOTAL,
  saved_count: 1,
  offset,
  position: null,
  segments: Array.from({ length: Math.min(32, TOTAL - offset) }, (_, step) => segment(offset + step, offset + step === 0 ? "" : `译文 ${offset + step}`)),
});

function renderReader(props: Partial<Parameters<typeof ChapterReader>[0]> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      <div className="rv-reader">{children}</div>
    </QueryClientProvider>
  );
  return { client, ...render(<ChapterReader chapterIndex={1} issues={[]} filterIssue={false} busy={false} initialized {...props} />, { wrapper }) };
}

describe("ChapterReader", () => {
  beforeEach(() => {
    // jsdom has no layout; the reader only needs the call to exist.
    Element.prototype.scrollIntoView = vi.fn();
    vi.mocked(api.chapterWindow).mockReset();
    vi.mocked(api.chapterUpdates).mockReset().mockResolvedValue([]);
    vi.mocked(api.chapterWindow).mockImplementation(async (_pid, _ci, offset, _limit, around) =>
      around === undefined ? windowAt(offset) : { ...windowAt(Math.floor((around - 100) / 32) * 32), position: around - 100 },
    );
  });

  it("reads the first window block and keeps a saved empty translation distinct from untranslated", async () => {
    renderReader();
    expect(await screen.findByText("Source 0")).toBeInTheDocument();
    expect(screen.getByText("(Empty translation)")).toBeInTheDocument();
    expect(screen.getByText("译文 1")).toBeInTheDocument();
    // Only the visible block is read and mounted; the rest of the chapter is a spacer.
    expect(api.chapterWindow).toHaveBeenCalledWith("p1", 1, 0, 32, undefined, expect.anything());
    expect(screen.queryByText("Source 40")).not.toBeInTheDocument();
    expect(screen.getAllByRole("listitem")[0]).toHaveAttribute("aria-setsize", "70");
  });

  it("answers a window invalidation with a target refresh, never a second source read", async () => {
    vi.mocked(api.chapterUpdates).mockResolvedValue([
      { index: 101, target: "新译文", target_before_polish: null, revision: "r1+", previous_revision: "r1" },
    ]);
    const { client } = renderReader();
    await screen.findByText("Source 0");
    const reads = vi.mocked(api.chapterWindow).mock.calls.length;
    await client.invalidateQueries({ queryKey: ["chapter-window", "p1"] });
    expect(await screen.findByText("新译文")).toBeInTheDocument();
    expect(api.chapterWindow).toHaveBeenCalledTimes(reads);
    expect(api.chapterUpdates).toHaveBeenCalledWith("p1", 1, expect.arrayContaining([{ index: 101, revision: "r1" }]), expect.anything());
  });

  it("opens the window around a jump target and mounts its block", async () => {
    renderReader({ focus: { segment: 150, nonce: 1 } });
    expect(await screen.findByText("Source 50")).toBeInTheDocument();
    expect(api.chapterWindow).toHaveBeenCalledWith("p1", 1, 0, 32, 150);
  });

  it("explains that editing is refused while a run is active", async () => {
    renderReader({ busy: true });
    fireEvent.click(await screen.findByText("Source 1"));
    fireEvent.click(screen.getByRole("button", { name: "Edit translation" }));
    await waitFor(() => expect(screen.getByRole("textbox")).toBeDisabled());
    expect(screen.getByRole("button", { name: "Save translation" })).toBeDisabled();
  });
});
