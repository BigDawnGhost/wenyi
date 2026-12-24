import { expect, test, type Page } from "@playwright/test";
import { pid, project } from "../../../packages/ui/sandbox/fixtures";
import { choose, openApp, ready, sent, sheet } from "../../../packages/ui/tests/e2e/app";

const term = (source: string, target: string, type = "term") => ({
  source, target, reading: "", type, gender: "", aliases: [], first_chapter: 0, note: "", status: "ok",
});
const terms = [
  term("地脉", "ley line"),
  ...Array.from({ length: 25 }, (_, i) => term(`Term ${String(i + 1).padStart(2, "0")}`, `Target ${i + 1}`, i % 2 ? "person" : "place")),
];
const glossaryPath = `/projects/${pid}/glossary/terms`;
const panel = (page: Page) => sheet(page).getByRole("tabpanel", { name: "Terms" });
const tools = (page: Page) => sheet(page).getByRole("toolbar", { name: "Glossary actions" });

test("the glossary pages through terms and searches on the server", async ({ page }) => {
  const api = await openApp(page, { hash: "#/library", overrides: { [glossaryPath]: terms } });
  await ready(page);
  await expect(panel(page)).toContainText(/26 terms · page 1 \/ \d+/);
  await panel(page).getByRole("button", { name: "Next" }).click();
  await expect(panel(page)).toContainText(/26 terms · page 2 \/ \d+/);
  await expect(panel(page).getByRole("button", { name: "Previous" })).toBeEnabled();

  await panel(page).getByRole("searchbox", { name: "Search terms" }).fill("地脉");
  await expect(panel(page).getByRole("button", { name: "View or edit 地脉" })).toBeVisible();
  await expect(panel(page)).toContainText(/1 terms · page 1 \/ 1/);
  expect(sent(api, "GET", `${glossaryPath}/page?q=地脉`).length).toBeGreaterThan(0);

  await panel(page).getByRole("searchbox", { name: "Search terms" }).fill("no such term");
  await expect(panel(page)).toContainText("No matching terms");
});

test("terms are added, edited and deleted through dialogs", async ({ page }) => {
  const api = await openApp(page, { hash: "#/library", overrides: { [glossaryPath]: [term("地脉", "ley line")] } });
  await ready(page);

  const add = tools(page).getByRole("button", { name: "Add term" });
  await add.click();
  let dialog = page.getByRole("dialog", { name: "Add term" });
  await expect(dialog.getByRole("button", { name: "Add term" })).toBeDisabled();
  await dialog.getByLabel("Source", { exact: true }).fill("霧の谷");
  await dialog.getByLabel("Translation", { exact: true }).fill("Mist Valley");
  // The type list opens inside the modal dialog, above its backdrop.
  await choose(dialog, "Term type", "Place");
  await expect(dialog.getByRole("combobox", { name: "Term type" })).toHaveText("Place");
  await dialog.getByRole("button", { name: "Add term" }).click();
  await expect(page.getByText("Added", { exact: true })).toBeVisible();
  await expect(dialog).toHaveCount(0);
  await expect(add).toBeFocused();
  expect(JSON.parse(sent(api, "POST", glossaryPath)[0].body!)).toMatchObject({ source: "霧の谷", target: "Mist Valley", type: "place" });
  await expect(panel(page).getByRole("button", { name: "View or edit 霧の谷" })).toBeVisible();

  await panel(page).getByRole("button", { name: "View or edit 地脉" }).click();
  dialog = page.getByRole("dialog", { name: "Term details" });
  await dialog.getByLabel("Translation", { exact: true }).fill("earth vein");
  await dialog.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Updated", { exact: true })).toBeVisible();
  expect(JSON.parse(sent(api, "PUT", `${glossaryPath}/地脉`)[0].body!)).toMatchObject({ target: "earth vein" });
  await expect(panel(page)).toContainText("earth vein");

  await panel(page).getByRole("button", { name: "Delete 地脉" }).click();
  dialog = page.getByRole("dialog", { name: "Delete term" });
  await expect(dialog).toContainText("Delete “地脉” from the glossary? This cannot be undone.");
  await dialog.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.getByText("Deleted", { exact: true })).toBeVisible();
  await expect(panel(page).getByRole("button", { name: "View or edit 地脉" })).toHaveCount(0);
  expect(sent(api, "DELETE", `${glossaryPath}/地脉`)).toHaveLength(1);
});

test("an import previews existing terms and sends only the entries kept", async ({ page }) => {
  const api = await openApp(page, { hash: "#/library", overrides: { [glossaryPath]: [term("地脉", "ley line")] } });
  await ready(page);
  await tools(page).getByRole("button", { name: "Import terms" }).click();
  const dialog = page.getByRole("dialog", { name: "Import terms" });
  const chooser = page.waitForEvent("filechooser");
  await dialog.getByRole("button", { name: "Browse files" }).click();
  await (await chooser).setFiles({
    name: "terms.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify([{ source: "地脉", target: "earth vein" }, { source: "新词", target: "new word" }])),
  });
  await expect(dialog).toContainText("2 entries read");
  await expect(dialog).toContainText("1 entries already exist.");
  await expect(dialog).toContainText("Current ley line → imported earth vein");
  const toggle = dialog.getByRole("button", { name: "Overwrite" });
  await expect(toggle).toHaveAttribute("aria-pressed", "true");
  await toggle.click();
  await expect(dialog.getByRole("button", { name: "Skip" })).toHaveAttribute("aria-pressed", "false");

  await dialog.getByRole("button", { name: "Import 1" }).click();
  await expect(page.getByText("Imported terms: 1")).toBeVisible();
  await expect(dialog).toHaveCount(0);
  const [imported] = sent(api, "POST", `/projects/${pid}/glossary/import`);
  expect(JSON.parse(imported.body!).terms.map((entry: { source: string }) => entry.source)).toEqual(["新词"]);
  await expect(panel(page)).toContainText("ley line");
  await expect(panel(page)).toContainText("new word");
});

test("conflicts resolve from the list and writes are disabled during a run", async ({ page }) => {
  const api = await openApp(page, {
    hash: "#/library",
    overrides: {
      [glossaryPath]: [term("霧の谷", "Mist Valley")],
      [`/projects/${pid}/glossary/conflicts`]: [
        { id: 7, source: "霧の谷", existing_target: "Mist Valley", proposed_target: "Valley of Mist", chapter: 0, note: null },
      ],
    },
  });
  await ready(page);
  // The conflicts bar is a disclosure above the list.
  await panel(page).getByText("Term conflicts to resolve").click();
  await panel(page).getByRole("button", { name: "Use “Valley of Mist”" }).click();
  await expect(page.getByText("Conflict resolved")).toBeVisible();
  expect(JSON.parse(sent(api, "POST", `/projects/${pid}/glossary/conflicts/7/resolve`)[0].body!))
    .toMatchObject({ decision: "proposed" });
  await expect(panel(page)).not.toContainText("Term conflicts to resolve");

  const running = { ...project, status: "translating" };
  api.state.writes[`/projects/${pid}`] = running;
  api.state.writes["/projects"] = [running];
  await page.reload();
  await expect(panel(page)).toContainText("A task is running, so the glossary is read-only until it finishes.");
  await expect(tools(page).getByRole("button", { name: "Add term" })).toBeDisabled();
  await expect(tools(page).getByRole("button", { name: "Import terms" })).toBeDisabled();
  await expect(panel(page).getByRole("button", { name: "Delete 霧の谷" })).toBeDisabled();
});

test("a summary saves itself when its tab is left, and sends only the changed text", async ({ page }) => {
  const api = await openApp(page, { hash: "#/library/summary" });
  await ready(page);
  const summary = sheet(page).getByRole("tabpanel", { name: "Summary" });
  const digests = () => sent(api, "PUT", `/projects/${pid}/chapter-digests/1`).map((request) => JSON.parse(request.body!));
  await expect(summary.getByRole("listitem", { name: "Chapter Two" })).toContainText("官道上的商队");
  await summary.getByRole("button", { name: "Edit summary: Chapter Two" }).click();
  await summary.getByRole("textbox", { name: "Edit summary text" }).fill("A new digest for chapter two.");
  await expect(summary.getByText("Saves when you stop typing or leave the field")).toBeVisible();
  expect(digests()).toHaveLength(0);

  const tabs = sheet(page).getByRole("tablist", { name: "Library" });
  await tabs.getByRole("tab", { name: "Style" }).click();
  await expect(page).toHaveURL(/#\/library\/style$/);
  await expect.poll(digests).toEqual([{ digest: "A new digest for chapter two." }]);
  expect(sent(api, "PUT", `/projects/${pid}/analysis`)).toHaveLength(0);
  await tabs.getByRole("tab", { name: "Summary" }).click();
  await expect(summary.getByRole("listitem", { name: "Chapter Two" })).toContainText("A new digest for chapter two.");
});

test("the style analysis saves each field on its own while editing", async ({ page }) => {
  const api = await openApp(page, { hash: "#/library/style" });
  await ready(page);
  const style = sheet(page).getByRole("tabpanel", { name: "Style" });
  await expect(style).toContainText("青年向奇幻冒险");
  await sheet(page).getByRole("button", { name: "Edit style analysis" }).click();
  await style.getByRole("textbox", { name: "Tone" }).fill("Quiet and tense");
  await style.getByRole("textbox", { name: "Pacing" }).fill("Slow");
  await sheet(page).getByRole("button", { name: "Finish editing style analysis" }).click();
  await expect(style.getByRole("textbox")).toHaveCount(0);
  await expect.poll(() => sent(api, "PUT", `/projects/${pid}/analysis`).length).toBe(2);
  // The second write carries the first one's change.
  expect(JSON.parse(sent(api, "PUT", `/projects/${pid}/analysis`)[1].body!).analysis).toMatchObject({ tone: "Quiet and tense", pacing: "Slow" });
  await page.reload();
  await expect(style).toContainText("Quiet and tense");
  await expect(style).toContainText("青年向奇幻冒险");
});

test("every summary of a long book is reachable in the list", async ({ page }) => {
  const digests = Array.from({ length: 130 }, (_, index) => ({
    index, title: `Chapter ${index + 1} with a fairly long descriptive title`, digest: `Digest ${index + 1}. `.repeat(12),
  }));
  await openApp(page, {
    hash: "#/library/summary",
    overrides: { [`/projects/${pid}/analysis`]: { analysis: { book_synopsis: "The whole book." }, chapter_digests: digests } },
  });
  await ready(page);
  const summary = sheet(page).getByRole("tabpanel", { name: "Summary" });
  await expect(summary.getByText("The whole book.")).toBeInViewport();
  const last = summary.getByRole("listitem", { name: /^Chapter 130 / });
  await expect(last).not.toBeInViewport();
  await summary.getByRole("list").hover();
  await page.mouse.wheel(0, 100_000);
  await expect(last).toBeInViewport({ ratio: 1 });
  const [card, text] = [await summary.boundingBox(), await last.boundingBox()];
  expect(text!.y + text!.height).toBeLessThanOrEqual(card!.y + card!.height);
});
