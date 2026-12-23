import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../lib/http";
import type { LibraryTab } from "../../hooks/useRoute";
import { configurePlatform, type PlatformServices } from "../../platform";
import { LibraryView } from "./LibraryView";

const api = vi.hoisted(() => ({
  listTermsPage: vi.fn(),
  listConflicts: vi.fn(),
  addTerm: vi.fn(),
  updateTerm: vi.fn(),
  deleteTerm: vi.fn(),
  resolveConflict: vi.fn(),
  lookupTerms: vi.fn(),
  importGlossary: vi.fn(),
  downloadGlossary: vi.fn(),
  getAnalysis: vi.fn(),
  updateAnalysis: vi.fn(),
  updateDigest: vi.fn(),
}));
const workflow = vi.hoisted(() => ({ busy: false }));

vi.mock("../../api", () => ({ api }));
vi.mock("../../api/client", () => ({ api }));
vi.mock("../../hooks/useActiveProject", () => ({ useActiveProjectId: () => "p1" }));
vi.mock("../../hooks/useWorkflow", () => ({ useWorkflow: () => ({ busy: workflow.busy }) }));
// The shared edit keys belong to another area; a stand-in exposes the same props as buttons.
vi.mock("../../components/EditTools/EditTools", () => ({
  EditTools: (props: { label: string; editing: boolean; onEdit: () => void; onSave?: () => void; saveBlocked?: string | null }) => (
    <div role="toolbar" aria-label="edit">
      <button type="button" onClick={props.onEdit}>Edit {props.label}</button>
      {props.editing ? (
        <button type="button" disabled={Boolean(props.saveBlocked)} onClick={props.onSave}>Save {props.label}</button>
      ) : null}
    </div>
  ),
}));

const term = (source: string, target: string) => ({
  source,
  target,
  reading: "",
  type: "person",
  gender: "",
  aliases: [],
  first_chapter: 0,
  note: "",
  status: "ok",
});

beforeAll(() => {
  configurePlatform({
    preferences: { get: () => "en", set: () => undefined, subscribe: () => () => undefined },
    capabilities: {},
  } as unknown as PlatformServices);
});

beforeEach(() => {
  workflow.busy = false;
  for (const fn of Object.values(api)) fn.mockReset();
  api.listTermsPage.mockResolvedValue({ items: [term("Poirot", "波洛")], total: 1 });
  api.listConflicts.mockResolvedValue([]);
  api.getAnalysis.mockResolvedValue({
    analysis: { tone: "calm", genre: "mystery", custom_field: { kept: true }, book_synopsis: "A train." },
    chapter_digests: [{ index: 0, title: "One", digest: "Snow." }],
  });
});

function renderView(tab: LibraryTab = "terms") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <LibraryView tab={tab} onTabChange={() => undefined} onGoChapter={() => undefined} />
    </QueryClientProvider>,
  );
}

const glossaryTool = (name: string) => within(screen.getByRole("toolbar", { name: "Glossary actions" })).getByRole("button", { name });

describe("glossary", () => {
  it("keeps the add dialog and its input open when the save fails", async () => {
    api.addTerm.mockRejectedValue(new ApiError({ status: 409, detail: "Term already exists; edit it or resolve its conflicts" }));
    renderView();
    await screen.findByText("Poirot");

    fireEvent.click(glossaryTool("Add term"));
    fireEvent.change(screen.getByLabelText("Source"), { target: { value: "Poirot" } });
    fireEvent.change(screen.getByLabelText("Translation"), { target: { value: "白罗" } });
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Add term" }));

    expect(await screen.findByText("Term already exists; edit it or resolve its conflicts")).toBeInTheDocument();
    expect(api.addTerm).toHaveBeenCalledWith("p1", expect.objectContaining({ source: "Poirot", target: "白罗", type: "term" }));
    expect(screen.getByLabelText("Translation")).toHaveValue("白罗");
  });

  it("refuses glossary writes while a run is active", async () => {
    workflow.busy = true;
    renderView();
    await screen.findByText("Poirot");
    expect(glossaryTool("Add term")).toBeDisabled();
    expect(glossaryTool("Import terms")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Delete Poirot" })).toBeDisabled();
    expect(screen.getAllByText(/glossary is read-only/).length).toBeGreaterThan(0);
  });

  it("deletes a term only after confirmation", async () => {
    api.deleteTerm.mockResolvedValue({ message: "deleted" });
    renderView();
    fireEvent.click(await screen.findByRole("button", { name: "Delete Poirot" }));
    expect(api.deleteTerm).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(api.deleteTerm).toHaveBeenCalledWith("p1", "Poirot"));
  });

  it("passes the search to the paged endpoint", async () => {
    renderView();
    await screen.findByText("Poirot");
    fireEvent.change(screen.getByRole("searchbox", { name: "Search terms" }), { target: { value: "波" } });
    await waitFor(() =>
      expect(api.listTermsPage).toHaveBeenCalledWith("p1", expect.objectContaining({ q: "波", offset: 0 }), expect.anything()),
    );
  });
});

describe("style analysis", () => {
  it("saves edited fields over the latest document and keeps unknown fields", async () => {
    api.updateAnalysis.mockResolvedValue({ ok: true });
    renderView("style");
    await screen.findByText("calm");

    fireEvent.click(screen.getByRole("button", { name: /^Edit/ }));
    fireEvent.change(screen.getByRole("textbox", { name: "Tone" }), { target: { value: "tense" } });
    fireEvent.click(screen.getByRole("button", { name: /^Save/ }));

    await waitFor(() =>
      expect(api.updateAnalysis).toHaveBeenCalledWith("p1", {
        tone: "tense",
        genre: "mystery",
        custom_field: { kept: true },
        book_synopsis: "A train.",
      }),
    );
  });

  it("shows an empty state before preparation instead of an error", async () => {
    api.getAnalysis.mockRejectedValue(new ApiError({ status: 409, detail: "Prepare the book before viewing the analysis" }));
    renderView("summary");
    expect(await screen.findByText("No analysis yet")).toBeInTheDocument();
  });
});
