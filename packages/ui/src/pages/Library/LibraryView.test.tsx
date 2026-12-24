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
  it("saves an edited field over the latest document and keeps every other field", async () => {
    // A small server: two fields left one after the other must both survive.
    const server = { tone: "calm", genre: "mystery", custom_field: { kept: true }, book_synopsis: "A train." };
    api.getAnalysis.mockImplementation(async () => ({ analysis: { ...server }, chapter_digests: [] }));
    api.updateAnalysis.mockImplementation(async (_pid: string, analysis: object) => void Object.assign(server, analysis));
    renderView("style");
    await screen.findByText("calm");

    fireEvent.click(screen.getByRole("button", { name: "Edit style analysis" }));
    const [tone, genre] = [screen.getByRole("textbox", { name: "Tone" }), screen.getByRole("textbox", { name: "Genre" })];
    fireEvent.change(tone, { target: { value: "tense" } });
    fireEvent.blur(tone);
    fireEvent.change(genre, { target: { value: "thriller" } });
    fireEvent.blur(genre);
    fireEvent.click(screen.getByRole("button", { name: "Finish editing style analysis" }));

    await waitFor(() => expect(api.updateAnalysis).toHaveBeenCalledTimes(2));
    expect(server).toEqual({ tone: "tense", genre: "thriller", custom_field: { kept: true }, book_synopsis: "A train." });
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.getByText("thriller")).toBeInTheDocument();
  });

  it("keeps the field of a failed save open after editing is finished", async () => {
    api.updateAnalysis.mockRejectedValueOnce(new ApiError({ status: 500, detail: "disk full" })).mockResolvedValue({ ok: true });
    renderView("style");
    await screen.findByText("calm");
    fireEvent.click(screen.getByRole("button", { name: "Edit style analysis" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Tone" }), { target: { value: "tense" } });
    fireEvent.blur(screen.getByRole("textbox", { name: "Tone" }));
    fireEvent.click(screen.getByRole("button", { name: "Finish editing style analysis" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Not saved: disk full");
    expect(screen.getByRole("textbox")).toHaveValue("tense");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.queryByRole("textbox")).not.toBeInTheDocument());
  });

  it("shows an empty state before preparation instead of an error", async () => {
    api.getAnalysis.mockRejectedValue(new ApiError({ status: 409, detail: "Prepare the book before viewing the analysis" }));
    renderView("summary");
    expect(await screen.findByText("No analysis yet")).toBeInTheDocument();
  });
});

describe("summaries", () => {
  const payload = (digest: string) => ({
    analysis: { book_synopsis: "A train." },
    chapter_digests: [{ index: 0, title: "One", digest }, { index: 1, title: "", digest: "" }],
  });
  const row = (name: string) => screen.getByRole("listitem", { name });

  it("lists the synopsis and every chapter with its text in place", async () => {
    api.getAnalysis.mockResolvedValue(payload("Snow."));
    renderView("summary");
    await screen.findByText("A train.");
    expect(screen.getAllByRole("listitem").map((item) => item.querySelector("h3")?.textContent)).toEqual(["Book synopsis", "One", "Chapter 2"]);
    expect(row("One")).toHaveTextContent("Snow.");
    expect(row("Chapter 2")).toHaveTextContent("No summary for this chapter yet");
    expect(within(row("Book synopsis")).queryByRole("button", { name: /Go to chapter/ })).not.toBeInTheDocument();
  });

  const edit = async (title: string, value: string) => {
    fireEvent.click(await screen.findByRole("button", { name: `Edit summary: ${title}` }));
    fireEvent.change(screen.getByRole("textbox"), { target: { value } });
    return screen.getByRole("textbox");
  };

  it("edits an entry in its row and returns focus to its edit key", async () => {
    api.getAnalysis.mockResolvedValue(payload("Snow."));
    renderView("summary");
    fireEvent.click(await screen.findByRole("button", { name: "Edit summary: One" }));
    expect(within(row("One")).getByRole("textbox")).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Edit summary: One" })).toHaveFocus();
    expect(api.updateDigest).not.toHaveBeenCalled();
  });

  it("saves an entry when another one is opened", async () => {
    api.getAnalysis.mockResolvedValue(payload("Snow."));
    api.updateDigest.mockResolvedValue({ ok: true });
    renderView("summary");
    fireEvent.blur(await edit("One", "Heavy snow."));
    fireEvent.click(screen.getByRole("button", { name: "Edit summary: Book synopsis" }));
    expect(within(row("Book synopsis")).getByRole("textbox")).toHaveFocus();
    expect(row("One")).toHaveTextContent("Heavy snow.");
    await waitFor(() => expect(api.updateDigest).toHaveBeenCalledExactlyOnceWith("p1", 0, "Heavy snow."));
  });

  it("saves an entry when the page is left", async () => {
    api.getAnalysis.mockResolvedValue(payload("Snow."));
    api.updateDigest.mockResolvedValue({ ok: true });
    const view = renderView("summary");
    await edit("One", "Heavy snow.");
    view.unmount();
    await waitFor(() => expect(api.updateDigest).toHaveBeenCalledExactlyOnceWith("p1", 0, "Heavy snow."));
  });

  it("keeps the draft in its row after a failed save so it can be retried", async () => {
    api.getAnalysis.mockResolvedValue(payload("Snow."));
    api.updateDigest.mockRejectedValueOnce(new ApiError({ status: 500, detail: "disk full" })).mockResolvedValue({ ok: true });
    renderView("summary");
    fireEvent.blur(await edit("One", "Heavy snow."));
    expect(await within(row("One")).findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("textbox")).toHaveValue("Heavy snow.");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Saved")).toBeInTheDocument();
    expect(api.updateDigest).toHaveBeenLastCalledWith("p1", 0, "Heavy snow.");
  });

  it("shows the newer saved text beside the draft and writes only after a choice", async () => {
    api.getAnalysis.mockResolvedValueOnce(payload("Snow.")).mockResolvedValue(payload("Rain."));
    api.updateDigest.mockResolvedValue({ ok: true });
    renderView("summary");
    fireEvent.blur(await edit("One", "Heavy snow."));
    expect(await within(row("One")).findByText("Rain.")).toBeInTheDocument();
    expect(api.updateDigest).not.toHaveBeenCalled();
    expect(screen.getByRole("textbox")).toHaveValue("Heavy snow.");
    fireEvent.click(screen.getByRole("button", { name: "Use my edit" }));
    await waitFor(() => expect(api.updateDigest).toHaveBeenCalledWith("p1", 0, "Heavy snow."));
  });

  it("refuses edits while a run is active", async () => {
    workflow.busy = true;
    renderView("summary");
    expect(await screen.findByRole("button", { name: "Edit summary: One" })).toBeDisabled();
  });
});
