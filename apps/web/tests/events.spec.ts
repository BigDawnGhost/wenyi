import { expect, test, type Page } from "@playwright/test";
import { pid } from "../../../packages/ui/sandbox/fixtures";
import { choose, openApp, ready, sent, sheet } from "../../../packages/ui/tests/e2e/app";

const list = (page: Page) => sheet(page).getByRole("list", { name: "Events" });

test("the event log lists newest first and filters by category and exact type", async ({ page }) => {
  const api = await openApp(page, { hash: "#/events" });
  await ready(page);
  const rows = list(page).getByRole("listitem");
  await expect(rows).toHaveCount(5);
  await expect(rows.first()).toContainText("Model connection refused");
  await expect(rows.last()).toContainText("Project initialized");

  const categories = sheet(page).getByRole("group", { name: "Event categories" });
  await categories.getByRole("button", { name: "Usage 1" }).click();
  await expect(categories.getByRole("button", { name: "Usage 1" })).toHaveAttribute("aria-pressed", "true");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("deepseek-flash");
  await categories.getByRole("button", { name: "All 5" }).click();
  await expect(rows).toHaveCount(5);

  await choose(sheet(page), "Exact event type", "chapter_done");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("Chapter 1 “Chapter One” translated");
  expect(sent(api, "GET", `/projects/${pid}/events?limit=1000&type=chapter_done`)).toHaveLength(1);
});

test("a failure event shows its readable fields but never the traceback", async ({ page }) => {
  await openApp(page, { hash: "#/events" });
  await ready(page);
  const failure = list(page).getByRole("listitem").first();
  await failure.getByRole("button").click();
  await expect(failure).toContainText("Model connection refused");
  await expect(sheet(page)).not.toContainText("Traceback");
  await expect(sheet(page)).not.toContainText("secret_module.py");
});
