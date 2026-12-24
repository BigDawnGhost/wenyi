import { useState, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../lib/http";
import type { ChapterSummary } from "../../model/types";
import { configurePlatform, type PlatformServices } from "../../platform";
import { ChapterRow } from "./ChapterRow";

const api = vi.hoisted(() => ({ updateChapterTitle: vi.fn() }));
const refresh = vi.hoisted(() => ({ chapters: () => undefined as void }));
vi.mock("../../api", () => ({ api }));
vi.mock("../../hooks/useActiveProject", () => ({ useActiveProjectId: () => "p1" }));
vi.mock("../../hooks/useAsync", () => ({ useInvalidate: () => async () => refresh.chapters() }));

beforeAll(() => {
  configurePlatform({
    preferences: { get: () => "en", set: () => undefined, subscribe: () => () => undefined },
  } as unknown as PlatformServices);
});

let client: QueryClient;
let stored: { title: string | null };
beforeEach(() => {
  client = new QueryClient();
  stored = { title: "Old title" };
  api.updateChapterTitle.mockReset();
  api.updateChapterTitle.mockImplementation(async (_pid: string, _index: number, body: { title_translated: string }) => {
    stored.title = body.title_translated;
  });
});

/** One row over a server that holds `stored`; a refresh shows what the server has. */
function Directory({ editBlock = null }: { editBlock?: string | null }) {
  const [title, setTitle] = useState(stored.title);
  refresh.chapters = () => setTitle(stored.title);
  const chapter = {
    index: 2, title: "Kapitel", title_translated: title, status: "done", word_count: 4, target_word_count: 4,
  } as unknown as ChapterSummary;
  return (
    <>
      <ChapterRow chapter={chapter} active={false} onSelect={() => undefined} editBlock={editBlock} />
      <button type="button">Elsewhere</button>
    </>
  );
}
const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;

const field = () => screen.getByRole("textbox", { name: "Translated title of chapter 3" });
const pencil = () => screen.getByRole("button", { name: "Edit the translated title of chapter 3" });
const open = (text: string) => {
  fireEvent.click(pencil());
  fireEvent.change(field(), { target: { value: text } });
};
const goElsewhere = () => act(() => screen.getByRole("button", { name: "Elsewhere" }).focus());

describe("chapter title editor", () => {
  it("saves on Enter, closes and gives focus back to the pencil", async () => {
    render(<Directory />, { wrapper });
    open("  New title ");
    fireEvent.keyDown(field(), { key: "Enter" });
    await screen.findByText("New title");
    expect(api.updateChapterTitle).toHaveBeenCalledExactlyOnceWith("p1", 2, {
      title_translated: "New title",
      expected_title_translated: "Old title",
    });
    await waitFor(() => expect(document.activeElement).toBe(pencil()));
  });

  it("saves when the person goes elsewhere and leaves their focus alone", async () => {
    render(<Directory />, { wrapper });
    open("New title");
    goElsewhere();
    await screen.findByText("New title");
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Elsewhere" }));
  });

  it("writes nothing for Escape, an unchanged title or an emptied one", async () => {
    render(<Directory />, { wrapper });
    open("New title");
    fireEvent.keyDown(field(), { key: "Escape" });
    await screen.findByText("Old title");

    fireEvent.click(pencil());
    goElsewhere();
    await screen.findByText("Old title");

    open("  ");
    goElsewhere();
    await screen.findByText("Old title");
    expect(api.updateChapterTitle).not.toHaveBeenCalled();
  });

  it("stays open when the title changed elsewhere and saves the choice", async () => {
    api.updateChapterTitle.mockImplementationOnce(async () => {
      stored.title = "Their title";
      throw new ApiError({ status: 409, detail: "This title changed" });
    });
    render(<Directory />, { wrapper });
    open("My title");
    goElsewhere();
    await screen.findByText("Their title");
    expect(field()).toHaveProperty("value", "My title");

    fireEvent.click(screen.getByRole("button", { name: "Use my edit" }));
    await waitFor(() => expect(stored.title).toBe("My title"));
    expect(api.updateChapterTitle).toHaveBeenLastCalledWith("p1", 2, {
      title_translated: "My title",
      expected_title_translated: "Their title",
    });
    await screen.findByText("My title");
  });

  it("keeps a title that could not be saved for the next visit", async () => {
    api.updateChapterTitle.mockRejectedValueOnce(new Error("offline"));
    const { unmount } = render(<Directory />, { wrapper });
    open("New title");
    goElsewhere();
    await screen.findByText(/Not saved/);
    unmount();

    render(<Directory />, { wrapper });
    expect(field()).toHaveProperty("value", "New title");
    expect(document.activeElement).not.toBe(field());
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(stored.title).toBe("New title"));
    await waitFor(() => expect(pencil()).toBeTruthy());
  });

  it("saves a title left during a run once the run is over", async () => {
    const { rerender } = render(<Directory />, { wrapper });
    open("New title");
    rerender(<Directory editBlock="A task is running" />);
    goElsewhere();
    expect(field()).toHaveProperty("value", "New title");
    expect(api.updateChapterTitle).not.toHaveBeenCalled();
    rerender(<Directory />);
    await screen.findByText("New title");
    expect(stored.title).toBe("New title");
  });
});
