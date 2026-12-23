import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../lib/http";
import type { Project } from "../../model/types";
import { configurePlatform, type PlatformServices } from "../../platform";
import { getActiveProjectId, setActiveProjectId } from "../../hooks/useActiveProject";
import { ProjectActionModals } from "./ProjectActionModals";

const request = vi.fn();

beforeAll(() => {
  configurePlatform({
    request: (path: string, init?: RequestInit) => request(path, init),
    download: vi.fn(),
    apiBase: () => "",
    setAuthToken: () => {},
    connectProgress: vi.fn(),
    authenticateProgress: vi.fn(),
    progressInterval: (_connected: boolean, fallback: number) => fallback,
    activity: { isForeground: () => true, subscribe: () => () => {} },
    preferences: { get: () => null, set: () => {}, subscribe: () => () => {} },
    bindSourceDrop: () => () => {},
    capabilities: {},
  } as unknown as PlatformServices);
});

// A block body: a function returned from beforeEach would run as a cleanup hook.
beforeEach(() => {
  request.mockReset();
});

function renderWith(node: ReactNode, client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return { client, ...render(<QueryClientProvider client={client}>{node}</QueryClientProvider>) };
}

const project = (id: string, name: string): Project => ({
  id,
  name,
  title: null,
  fmt: "epub",
  source_lang: "en",
  target_lang: "zh",
  status: "ready",
  error: null,
  initialized: true,
  strategy: null,
  created_at: null,
  available: true,
  source_changed: false,
});

describe("create project", () => {
  it("keeps the form and explains an upload the server refused", async () => {
    request.mockImplementation((path: string, init?: RequestInit) => {
      if (path === "/capabilities") {
        return Promise.resolve({
          languages: [{ code: "en", name: "English" }, { code: "zh", name: "Chinese" }],
          input_formats: ["epub"],
          output_formats: [],
          pdf: { backends: [], export_backends: [] },
          providers: [],
          default_models: {},
          operations: [],
        });
      }
      if (path === "/strategies/templates") return Promise.resolve([]);
      if (path === "/projects" && init?.method === "POST") {
        return Promise.reject(new ApiError({ status: 413, code: "source_too_large", detail: "Too large" }));
      }
      return Promise.reject(new Error(`unexpected ${path}`));
    });
    const user = userEvent.setup();
    const onCreated = vi.fn();
    renderWith(<ProjectActionModals request={{ kind: "create" }} onClose={() => {}} onCreated={onCreated} />);

    await screen.findByText("EPUB");
    await user.upload(screen.getByLabelText("Upload source"), new File(["text"], "Pale Fire.epub"));
    expect(screen.getByLabelText("Project name")).toHaveValue("Pale Fire");

    await user.click(screen.getByRole("button", { name: "Create project" }));
    expect(await screen.findByText("That file is larger than the 512 MiB upload limit.")).toBeInTheDocument();
    expect(screen.getByLabelText("Project name")).toHaveValue("Pale Fire");
    expect(screen.getByRole("button", { name: "Create project" })).toBeEnabled();
    expect(onCreated).not.toHaveBeenCalled();
  });
});

describe("delete project", () => {
  it("stays on the confirmation after a failure, then settles the selection elsewhere", async () => {
    const doomed = project("p1", "Pale Fire");
    const other = project("p2", "Orient Express");
    setActiveProjectId(doomed.id);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["projects"], [doomed, other]);
    request.mockImplementation((path: string) => (path === "/projects" ? Promise.resolve([other]) : Promise.reject(new Error("x"))));
    request.mockImplementationOnce(() => Promise.reject(new ApiError({ status: 409, code: "project_busy", detail: "Busy" })));
    const user = userEvent.setup();
    renderWith(
      <ProjectActionModals request={{ kind: "delete", project: doomed }} onClose={() => {}} onCreated={() => {}} />,
      client,
    );

    await user.click(screen.getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("The project is busy. Try again when the current task finishes.")).toBeInTheDocument();
    expect(getActiveProjectId()).toBe("p1");

    request.mockImplementationOnce(() => Promise.resolve({ message: "deleted" }));
    await user.click(screen.getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("Project “Pale Fire” deleted")).toBeInTheDocument();
    await waitFor(() => expect(getActiveProjectId()).toBe("p2"));
    expect(request).toHaveBeenCalledWith("/projects/p1", { method: "DELETE" });
  });
});
