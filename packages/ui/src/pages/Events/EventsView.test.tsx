import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { EventOut } from "../../model/types";
import { EventsView } from "./EventsView";

const api = vi.hoisted(() => ({ listEvents: vi.fn() }));
vi.mock("../../api", () => ({ api, EVENT_LIMIT: 3 }));
vi.mock("../../hooks/useActiveProject", () => ({ useActiveProjectId: () => "p1" }));
vi.mock("../../hooks/useWorkflow", () => ({ useWorkflow: () => ({ busy: false }) }));
vi.mock("../../hooks/useProgress", () => ({ useProgressInterval: () => false }));
vi.mock("../../platform", () => ({
  platform: () => ({ preferences: { get: () => "en", set: () => {}, subscribe: () => () => {} } }),
}));

const event = (id: number, type: string, payload: Record<string, unknown>): EventOut => ({
  id,
  type,
  payload,
  created_at: "2026-03-04T05:06:07Z",
});

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <EventsView />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  api.listEvents.mockReset();
  api.listEvents.mockImplementation(async (_pid: string, type?: string) =>
    type === "llm_usage"
      ? [event(1, "llm_usage", { operation: "translation.body", model: "m", prompt_tokens: 5, completion_tokens: 2 })]
      : [
          event(1, "llm_usage", { operation: "translation.body", model: "m", prompt_tokens: 5, completion_tokens: 2 }),
          event(2, "pipeline_error", { kind: "translation", error: "Boom\nTraceback: …", traceback: "Traceback (most recent call last)" }),
          event(3, "chapter_done", { chapter: 0, title: "Opening", segment_count: 4 }),
        ],
  );
});

describe("EventsView", () => {
  it("lists the newest event first and says when the log is capped", async () => {
    mount();
    const list = await screen.findByRole("list", { name: "Events" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows.map((row) => row.dataset.type)).toEqual(["chapter_done", "pipeline_error", "llm_usage"]);
    expect(screen.getByText(/Only the newest 3 events are loaded/)).toBeInTheDocument();
    expect(within(rows[1]).getByText("Task failed (Book translation): Boom")).toBeInTheDocument();
  });

  it("expands a payload as readable fields without the traceback", async () => {
    mount();
    const list = await screen.findByRole("list", { name: "Events" });
    const row = within(list).getAllByRole("listitem")[1];
    fireEvent.click(within(row).getByRole("button"));
    const details = within(row).getByLabelText("Event details");
    expect(within(details).getByText("kind")).toBeInTheDocument();
    expect(within(details).queryByText("traceback")).toBeNull();
    expect(details.textContent).not.toContain("most recent call last");
  });

  it("asks the server for an exact type", async () => {
    mount();
    await screen.findByRole("list", { name: "Events" });
    fireEvent.click(screen.getByRole("button", { name: /^Usage 1$/ }));
    fireEvent.click(screen.getByRole("combobox", { name: "Exact event type" }));
    fireEvent.click(await screen.findByRole("option", { name: "llm_usage" }));
    await waitFor(() => expect(api.listEvents).toHaveBeenCalledWith("p1", "llm_usage"));
    await waitFor(() => expect(screen.getByText("“llm_usage” events: 1.")).toBeInTheDocument());
  });
});
