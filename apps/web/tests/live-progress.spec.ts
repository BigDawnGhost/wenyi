import { expect, test, type WebSocketRoute } from "@playwright/test";
import { chapterTexts, pid, project, workflow } from "../../../packages/ui/sandbox/fixtures";
import { openApp, ready, sent, sheet } from "../../../packages/ui/tests/e2e/app";

const ready_ = { ...project, status: "ready", done_chapters: 0 };
const pending = Object.values(chapterTexts).map((chapter) => ({
  index: chapter.index, title: chapter.title, title_translated: null, status: "pending",
  word_count: chapter.segments.length, target_word_count: 0,
}));

test("the status key starts a run, live frames move the phases, and pause is sent", async ({ page }) => {
  let socket: WebSocketRoute | undefined;
  const api = await openApp(page, {
    overrides: {
      "/projects": [ready_],
      [`/projects/${pid}`]: ready_,
      [`/projects/${pid}/chapters`]: pending,
      [`/projects/${pid}/workflow`]: { ...workflow, status: "ready", run_id: null },
    },
  });
  // Registered after fakeApi, so this handler answers the project's socket.
  await page.routeWebSocket(`**/ws/projects/${pid}/progress`, (ws) => {
    socket = ws;
  });
  await page.reload();
  await ready(page);

  // The run is accepted: every later read sees it running under a new run id.
  await page.route(`**/api/projects/${pid}/translate`, async (route) => {
    const running = { ...ready_, status: "translating" };
    api.state.writes["/projects"] = [running];
    api.state.writes[`/projects/${pid}`] = running;
    api.state.writes[`/projects/${pid}/workflow`] = { ...workflow, status: "running", run_id: "run-b" };
    await route.fallback();
  });

  const key = sheet(page).getByRole("button", { name: "Project status: Ready" });
  await key.click();
  const details = sheet(page).getByRole("group", { name: "Project status details" });
  await details.getByRole("button", { name: "Start translation" }).click();
  await expect(page.getByText("Task submitted")).toBeVisible();
  await expect(sheet(page).getByRole("button", { name: "Project status: Translating" })).toBeVisible();
  expect(sent(api, "POST", `/projects/${pid}/translate`)).toHaveLength(1);

  await expect.poll(() => socket !== undefined).toBe(true);
  const phases = details.getByRole("list", { name: "Phase status" });
  socket!.send(JSON.stringify({
    kind: "translation", project_id: pid, run_id: "run-b", label: "progress.stage.chapter", done: 2, total: 7,
  }));
  await expect(phases.getByRole("listitem").filter({ hasText: "Translation" })).toContainText("2 / 7 (29%)");
  await expect(phases.getByRole("listitem").filter({ hasText: "Preparation" })).toContainText("Done");
  // Preparation 100 + translation 29 + review 0, averaged.
  await expect(sheet(page).getByRole("progressbar", { name: "Overall workflow progress" }))
    .toHaveAttribute("aria-valuenow", "43");

  // A frame of another run is not shown as this run's progress.
  socket!.send(JSON.stringify({
    kind: "translation", project_id: pid, run_id: "run-old", label: "progress.stage.chapter", done: 6, total: 7,
  }));
  socket!.send(JSON.stringify({
    kind: "translation", project_id: pid, run_id: "run-b", label: "progress.stage.chapter", done: 5, total: 7,
  }));
  await expect(phases.getByRole("listitem").filter({ hasText: "Translation" })).toContainText("5 / 7 (71%)");

  await details.getByRole("button", { name: "Pause" }).click();
  await expect(page.getByText("Pause requested.")).toBeVisible();
  expect(sent(api, "POST", `/projects/${pid}/pause`)).toHaveLength(1);
  // The overview's floating task key offers the same control.
  await expect(sheet(page).getByRole("toolbar", { name: "Translation task" }).getByRole("button", { name: "Pause" }))
    .toHaveAttribute("aria-pressed", "true");
});

test("a failure frame shows the readable reason on the status key", async ({ page }) => {
  let socket: WebSocketRoute | undefined;
  const failed = { ...project, status: "error" };
  await openApp(page, {
    overrides: {
      "/projects": [failed],
      [`/projects/${pid}`]: failed,
      [`/projects/${pid}/workflow`]: { ...workflow, status: "error", run_id: "run-c" },
    },
  });
  await page.routeWebSocket(`**/ws/projects/${pid}/progress`, (ws) => {
    socket = ws;
  });
  await page.reload();
  await ready(page);
  await expect.poll(() => socket !== undefined).toBe(true);
  socket!.send(JSON.stringify({
    kind: "error", project_id: pid, run_id: "run-c", code: "queue_unavailable", message: "Traceback: redis gone",
  }));
  const key = sheet(page).getByRole("button", { name: /^Project status: .* \(has an error message\)$/ });
  await key.click();
  const alert = sheet(page).getByRole("group", { name: "Project status details" }).getByRole("alert");
  await expect(alert).toHaveText("The task queue is unavailable. Try again in a moment.");
  await expect(sheet(page).getByRole("group", { name: "Project status details" }).getByRole("button", { name: "Resume task" }))
    .toBeVisible();
});
