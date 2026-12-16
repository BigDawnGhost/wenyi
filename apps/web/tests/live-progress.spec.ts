import { expect, test, type WebSocketRoute } from "@playwright/test";
import { fakeApi, pid, project, chapter, workflow } from "../../../packages/ui/sandbox/fixtures";

test("ordinary progress displays its label without refreshing unrelated snapshots", async ({ page }) => {
  await page.clock.install({ time: new Date("2025-01-01T00:00:00Z") });
  await fakeApi(page, { [`/projects/${pid}/workflow`]: { ...workflow, status: "running" } });
  let socket: WebSocketRoute | undefined;
  await page.routeWebSocket("**/ws/**", ws => ws.onMessage(() => {
    socket = ws;
    ws.send(JSON.stringify({ kind: "snapshot", project: { id: pid } }));
  }));
  const reads: string[] = [];
  page.on("request", req => {
    if (req.resourceType() === "fetch" && req.url().includes(`/api/projects/${pid}`))
      reads.push(new URL(req.url()).pathname);
  });
  await page.goto(`/projects/${pid}`);
  await expect(page.getByText("24 / 24 paragraphs", { exact: true })).toBeVisible();
  await expect(page.getByRole("status")).toContainText("Waiting for progress updates");
  await expect.poll(() => !!socket).toBe(true);
  await page.clock.pauseAt(new Date("2025-01-01T00:01:00Z"));
  reads.length = 0;
  for (const kind of ["progress", "translation"]) {
    socket!.send(JSON.stringify({ kind, project_id: pid, run_id: workflow.run_id, label: `Stage ${kind}` }));
    await expect(page.getByRole("status")).toContainText(`Stage ${kind}`);
    await page.clock.runFor(600);
    // Deliver network callbacks before measuring absence of duplicate reads.
    await page.evaluate(() => document.body.clientWidth);
    if (kind === "progress") expect(reads).toEqual([]);
    else {
      await expect.poll(() => reads.length).toBe(2);
      expect(reads.sort()).toEqual([`/api/projects/${pid}/chapters`, `/api/projects/${pid}/stats`]);
    }
  }
});

test("run time ticks during a long batch and stops on pause without reloading", async ({
  page,
}) => {
  await page.clock.install();
  let paused = false;
  await fakeApi(page);
  await page.route(`**/api/projects/${pid}`, (route) =>
    route.fulfill({
      json: {
        ...project,
        status: paused ? "paused" : "translating",
      },
    }),
  );
  await page.route(`**/api/projects/${pid}/stats`, (route) =>
    route.fulfill({
      json: {
        usage: { totals: { total_tokens: 15, calls: 1 } },
        timing: {
          total_seconds: paused ? 27 : 22,
          runs: [
            {
              id: "old",
              elapsed_seconds: 20,
              status: "completed",
              operation: "prepare",
            },
            {
              id: "active",
              elapsed_seconds: paused ? 7 : 2,
              status: paused ? "interrupted" : "running",
              operation: "workflow",
            },
          ],
        },
        live: paused
          ? null
          : {
              run_id: "run-a",
              updated_at: "2026-09-23T00:00:00Z",
              valid_for_seconds: 10,
            },
      },
    }),
  );
  await page.goto(`/projects/${pid}`);
  const metrics = page
    .getByRole("region", { name: "Total usage & run time" })
    .locator("dl");
  await expect(metrics).toContainText("22 s");
  await page.clock.runFor(3000);
  await expect(metrics).toContainText("25 s");
  paused = true;
  await page.clock.runFor(3000);
  await expect(metrics).toContainText("27 s");
  await page.clock.runFor(20000);
  await expect(metrics).toContainText("27 s");
});

test("socket events refresh saved batch counts, usage, and final state", async ({
  page,
}) => {
  await page.clock.install();
  await fakeApi(page);
  let finished = false;
  let saved = 0;
  let tokens = 10;
  let socket: WebSocketRoute | undefined;
  await page.route(`**/api/projects/${pid}`, (route) =>
    route.fulfill({
      json: {
        ...project,
        status: finished ? "done" : "translating",
      },
    }),
  );
  await page.route(`**/api/projects/${pid}/chapters`, (route) =>
    route.fulfill({
      json: [
        {
          ...chapter,
          target_word_count: saved,
          status: finished ? "done" : "translating",
        },
      ],
    }),
  );
  await page.route(`**/api/projects/${pid}/workflow`, (route) =>
    route.fulfill({
      json: {
        ...workflow,
        status: finished ? "done" : "running",
      },
    }),
  );
  await page.route(`**/api/projects/${pid}/stats`, (route) =>
    route.fulfill({
      json: {
        usage: { totals: { total_tokens: tokens, calls: 1 } },
        timing: { total_seconds: 5, runs: [] },
      },
    }),
  );
  await page.routeWebSocket("**/ws/projects/*/progress", (ws) => {
    socket = ws;
  });
  await page.goto(`/projects/${pid}`);
  await expect(page.getByText("0 / 12 paragraphs", { exact: true })).toBeVisible();
  const metrics = page
    .getByRole("region", { name: "Total usage & run time" })
    .locator("dl");
  await expect(metrics).toContainText("10");
  await expect.poll(() => !!socket).toBe(true);
  saved = 4;
  tokens = 1234;
  socket!.send(
    JSON.stringify({
      kind: "translation",
      project_id: pid,
      run_id: "run-a",
      label: "Batch saved",
      done: 4,
      total: 12,
    }),
  );
  await page.clock.runFor(1000);
  await expect(page.getByText("4 / 12 paragraphs", { exact: true })).toBeVisible();
  await expect(metrics).toContainText("1,234");
  await expect(page.getByRole("status")).toContainText("Batch saved");
  // Background statistics updates must not replace the latest stage label.
  tokens = 2345;
  socket!.send(
    JSON.stringify({ kind: "stats", project_id: pid, run_id: "run-a" }),
  );
  await page.clock.runFor(1000);
  await expect(metrics).toContainText("2,345");
  await expect(page.getByRole("status")).toContainText("Batch saved");
  finished = true;
  saved = 12;
  tokens = 3456;
  socket!.send(
    JSON.stringify({ kind: "state", project_id: pid, run_id: "run-a" }),
  );
  await page.clock.runFor(1000);
  await expect(page.getByText("12 / 12 paragraphs", { exact: true })).toBeVisible();
  await expect(metrics).toContainText("3,456");
  // A finished book offers no task control: the pause button leaves, and
  // nothing takes its place.
  await expect(
    page.locator('[data-slot="page.header"]').getByRole("button"),
  ).toHaveCount(0);
  socket!.send(
    JSON.stringify({
      kind: "translation",
      project_id: "other",
      run_id: "run-a",
      label: "Wrong book",
    }),
  );
  socket!.send(
    JSON.stringify({
      kind: "translation",
      project_id: pid,
      run_id: "old-run",
      label: "Old run",
    }),
  );
  await page.clock.runFor(1000);
  await expect(page.getByRole("status")).not.toContainText("Wrong book");
  await expect(page.getByRole("status")).not.toContainText("Old run");
});

test("expired telemetry freezes the clock and a resumed run keeps cumulative time", async ({
  page,
}) => {
  await page.clock.install({ time: new Date("2026-09-23T00:00:00Z") });
  await fakeApi(page);
  let resumed = false;
  let resumeRequested = false;
  let releaseResume!: () => void;
  const resumeResponse = new Promise<void>((resolve) => {
    releaseResume = resolve;
  });
  await page.route(`**/api/projects/${pid}`, (route) =>
    route.fulfill({ json: { ...project, status: "translating" } }),
  );
  await page.route(`**/api/projects/${pid}/stats`, async (route) => {
    if (resumed) {
      resumeRequested = true;
      await resumeResponse;
    }
    await route.fulfill({
      json: {
        timing: {
          total_seconds: resumed ? 41 : 22,
          runs: [
            {
              id: "previous",
              elapsed_seconds: resumed ? 40 : 20,
              status: "completed",
            },
            {
              id: resumed ? "new" : "active",
              elapsed_seconds: resumed ? 1 : 2,
              status: "running",
            },
          ],
        },
        live: {
          run_id: resumed ? "new-run" : "run-a",
          updated_at: resumed ? "2026-09-23T00:01:00Z" : "2026-09-23T00:00:00Z",
          valid_for_seconds: 10,
        },
      },
    });
  });
  await page.goto(`/projects/${pid}`);
  const totals = page
    .getByRole("region", { name: "Total usage & run time" })
    .locator("dl");
  await expect(totals).toContainText("22 s");
  // Let the page load normally, then expire the heartbeat and freeze real-time ticking.
  await page.clock.pauseAt(new Date("2026-09-23T00:01:00Z"));
  await expect(totals).toContainText("32 s");
  await page.clock.runFor(12000);
  await expect(totals).toContainText("32 s");
  resumed = true;
  // Hold the new snapshot until polling has run and the clock is stationary again.
  await expect
    .poll(async () => {
      await page.clock.runFor(5000);
      return resumeRequested;
    })
    .toBe(true);
  releaseResume();
  await expect
    .poll(async () => {
      // Deliver query notifications without advancing the resumed run's clock.
      await page.clock.runFor(0);
      return totals.textContent();
    })
    .toContain("41 s");
  await page.clock.runFor(3000);
  await expect(totals).toContainText("44 s");
});

test("newer cached progress wins and reconnecting refreshes without a page reload", async ({
  page,
}) => {
  await page.clock.install();
  await fakeApi(page);
  let latest = "Waiting";
  const sockets: WebSocketRoute[] = [];
  const auth: unknown[] = [];
  await page.route(`**/api/projects/${pid}/workflow`, (route) =>
    route.fulfill({
      json: {
        ...workflow,
        status: "running",
        progress: {
          kind: "translation",
          project_id: pid,
          run_id: "run-a",
          label: latest,
          updated_at:
            latest === "Waiting"
              ? "2026-09-23T00:00:00Z"
              : "2026-09-23T00:00:02Z",
        },
      },
    }),
  );
  await page.routeWebSocket("**/ws/projects/*/progress", (ws) => {
    sockets.push(ws);
    ws.onMessage((data) => auth.push(JSON.parse(String(data))));
  });
  await page.goto(`/projects/${pid}`);
  await expect(page.getByRole("status")).toContainText("Waiting");
  await expect.poll(() => auth.length).toBe(1);
  const current = sockets[sockets.length - 1];
  current.send(
    JSON.stringify({
      kind: "translation",
      project_id: pid,
      run_id: "run-a",
      label: "Older socket stage",
      updated_at: "2026-09-23T00:00:01Z",
    }),
  );
  await page.clock.runFor(100);
  await expect(page.getByRole("status")).toContainText("Older socket stage");
  latest = "Newer persisted stage";
  await page.clock.runFor(3000);
  await expect(page.getByRole("status")).toContainText(latest);
  await current.close();
  await page.clock.runFor(100);
  await expect(page.locator('[data-progress-connection="polling"]')).toBeVisible();
  latest = "Recovered stage";
  await page.clock.runFor(1500);
  await expect.poll(() => auth.length).toBe(2);
  await expect(page.getByRole("status")).toContainText(latest);
});
test("a worker failure replaces the stage line until the next run starts", async ({
  page,
}) => {
  await page.clock.install();
  await fakeApi(page);
  let socket: WebSocketRoute | undefined;
  let workflowReads = 0;
  let current = { status: "running", run_id: "run-a" };
  await page.route(`**/api/projects/${pid}`, (route) =>
    route.fulfill({
      json: { ...project, status: current.status === "error" ? "error" : "translating" },
    }),
  );
  // No persisted progress, so the stage text can only come from the socket
  // events this test sends.
  await page.route(`**/api/projects/${pid}/workflow`, (route) => {
    workflowReads++;
    return route.fulfill({ json: { ...workflow, ...current, progress: null } });
  });
  await page.routeWebSocket("**/ws/projects/*/progress", (ws) => {
    // A routed socket can exist before React's live subscription is ready.
    ws.onMessage(() => { socket = ws; });
  });
  await page.goto(`/projects/${pid}`);
  const panel = page.getByRole("region", { name: "Current workflow", exact: true });
  await expect(panel.getByRole("status")).toHaveText("Waiting for progress updates");
  await expect.poll(() => !!socket).toBe(true);
  socket!.send(
    JSON.stringify({
      kind: "translation",
      project_id: pid,
      run_id: "run-a",
      label: "Batch saved",
      done: 4,
      total: 12,
    }),
  );
  await expect(panel.getByRole("status")).toContainText("Batch saved");
  const readsBeforeError = workflowReads;
  current = { status: "error", run_id: "run-a" };
  socket!.send(
    JSON.stringify({
      kind: "error",
      project_id: pid,
      run_id: "run-a",
      code: "pipeline_failed",
      message: "Provider connection failed",
    }),
  );
  // Exercise the coalesced invalidation rather than asserting the pre-event DOM.
  await page.clock.runFor(500);
  await expect.poll(() => workflowReads).toBeGreaterThan(readsBeforeError);
  // The frame's own reason has to reach the page. The code is unknown to the
  // client, so the text that survives is the message the worker sent. It
  // takes the stage line's place, once, rather than stacking beside it.
  await expect(panel.getByRole("alert")).toHaveText("Provider connection failed");
  await expect(page.getByRole("alert")).toHaveCount(1);
  await expect(panel.getByRole("status")).toHaveText("");
  // A resume starts another run on the same socket; the old failure is not
  // its reason.
  current = { status: "running", run_id: "run-b" };
  await page.getByRole("button", { name: "Resume task" }).click();
  await expect(panel.getByRole("alert")).toHaveCount(0);
  await expect(panel.getByRole("status")).toHaveText("Waiting for progress updates");
  socket!.send(
    JSON.stringify({
      kind: "translation",
      project_id: pid,
      run_id: "run-b",
      label: "Recovered after error",
      done: 1,
      total: 12,
    }),
  );
  await expect(panel.getByRole("status")).toContainText("Recovered after error");
});

test("a known failure code is shown in the interface language in the current workflow", async ({
  page,
}) => {
  await page.clock.install();
  await fakeApi(page);
  let socket: WebSocketRoute | undefined;
  // The live failure code names the reason in the interface language; the
  // saved reason is what is left after a reload. Neither reaches the
  // application shell.
  await page.route(`**/api/projects/${pid}`, (route) =>
    route.fulfill({
      json: {
        ...project,
        status: "error",
        error: "Provider connection failed",
      },
    }),
  );
  await page.route(`**/api/projects/${pid}/workflow`, (route) =>
    route.fulfill({
      json: { ...workflow, status: "error", run_id: "run-a", progress: null },
    }),
  );
  await page.routeWebSocket("**/ws/projects/*/progress", (ws) => {
    ws.onMessage(() => { socket = ws; });
  });
  await page.goto(`/projects/${pid}`);
  await expect.poll(() => !!socket).toBe(true);
  socket!.send(
    JSON.stringify({
      kind: "error",
      project_id: pid,
      run_id: "run-a",
      code: "project_busy",
      // Deliberately not the localized copy: a per-code translation must win,
      // which is the only thing that distinguishes this from echoing the frame.
      message: "raw worker text",
    }),
  );
  const workflowPanel = page.getByRole("region", { name: "Current workflow", exact: true });
  const banner = workflowPanel
    .getByRole("alert")
    .filter({ hasText: "The project is busy. Try again when the current task finishes." });
  await expect(banner).toBeVisible();
  // The frame's own message must not leak through next to the localized copy,
  // and the saved reason is not repeated beside it.
  await expect(banner).not.toContainText("raw worker text");
  await expect(page.getByRole("alert")).toHaveCount(1);
  await page.reload();
  await expect(workflowPanel.getByRole("alert")).toHaveText("Provider connection failed");
  await expect(page.getByRole("alert")).toHaveCount(1);
  await page.getByRole("link", { name: "Glossary", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Glossary", exact: true })).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
});
