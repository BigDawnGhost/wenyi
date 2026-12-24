import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { configurePlatform, type OptionalCapabilities, type PlatformServices } from "../../platform";
import { ExportView } from "./ExportView";

const api = vi.hoisted(() => ({
  getProject: vi.fn(),
  capabilities: vi.fn(),
  getConfig: vi.fn(),
  listExports: vi.fn(),
  createExport: vi.fn(),
  downloadExport: vi.fn(),
}));
const capabilities = vi.hoisted<OptionalCapabilities>(() => ({}));

vi.mock("../../api", () => ({ api }));
vi.mock("../../hooks/useActiveProject", () => ({ useActiveProjectId: () => "p1" }));
vi.mock("../../hooks/useWorkflow", () => ({ useWorkflow: () => ({ busy: false }) }));

const project = { id: "p1", name: "Book", fmt: "epub", status: "done", output_formats: ["epub", "txt", "html", "markdown", "docx"] };
const done = { id: 7, project_id: "p1", format: "epub", status: "done", path: "exports/7/book.zh.epub", size: 2048, created_at: "2026-01-02T03:04:05Z", options: { bilingual: false }, error: null };

beforeAll(() => {
  configurePlatform({
    preferences: { get: () => "en", set: () => undefined, subscribe: () => () => undefined },
    capabilities,
  } as unknown as PlatformServices);
});

beforeEach(() => {
  delete capabilities.saveExport;
  for (const fn of Object.values(api)) fn.mockReset();
  api.getProject.mockResolvedValue(project);
  api.capabilities.mockResolvedValue({ output_formats: ["epub", "txt", "html", "markdown", "pdf", "docx"], pdf: { backends: ["mineru", "babeldoc"], export_backends: ["babeldoc"] } });
  api.getConfig.mockResolvedValue({ effective: { output: { bilingual: true, bilingual_order: "source_first", about_page: true } } });
  api.listExports.mockResolvedValue([done]);
});

function renderView() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ExportView />
    </QueryClientProvider>,
  );
}

describe("ExportView", () => {
  it("queues an export with the configured defaults and the chosen format", async () => {
    api.createExport.mockResolvedValue({ job_id: "j", project_id: "p1", kind: "export", export_id: 8 });
    renderView();
    const generate = await screen.findByRole("button", { name: "Generate export" });
    await waitFor(() => expect(generate).toBeEnabled());
    expect(screen.getByRole("button", { name: "PDF" })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "DOCX" }));
    fireEvent.click(generate);

    await waitFor(() =>
      expect(api.createExport).toHaveBeenCalledWith("p1", {
        format: "docx",
        bilingual: true,
        order: "source_first",
        about_page: true,
        preserve_source_style: false,
      }),
    );
    await waitFor(() => expect(api.listExports).toHaveBeenCalledTimes(2));
  });

  it("downloads a finished export from the history", async () => {
    api.downloadExport.mockResolvedValue(undefined);
    renderView();
    fireEvent.click(await screen.findByRole("button", { name: "Download book.zh.epub" }));
    await waitFor(() => expect(api.downloadExport).toHaveBeenCalledWith("p1", 7));
  });

  it("creates no task and shows no error when the native save picker is dismissed", async () => {
    const saveExport = vi.fn().mockResolvedValue(null);
    capabilities.saveExport = saveExport;
    renderView();
    const generate = await screen.findByRole("button", { name: "Generate and save…" });
    await waitFor(() => expect(generate).toBeEnabled());
    fireEvent.click(generate);
    await waitFor(() => expect(saveExport).toHaveBeenCalledWith("p1", expect.objectContaining({ bilingual: true, format: undefined })));
    expect(api.createExport).not.toHaveBeenCalled();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("explains why export is unavailable before the source is parsed", async () => {
    api.getProject.mockResolvedValue({ ...project, output_formats: [] });
    renderView();
    expect(await screen.findByText("Export becomes available once the source has been parsed.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate export" })).toBeDisabled();
  });
});
