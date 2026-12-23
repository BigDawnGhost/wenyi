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

test("style and summary tabs edit only the changed text", async ({ page }) => {
  const api = await openApp(page, { hash: "#/library/summary" });
  await ready(page);
  const summary = sheet(page).getByRole("tabpanel", { name: "Summary" });
  await summary.getByRole("button", { name: "02 Chapter Two" }).click();
  await expect(summary.getByRole("region", { name: "Summary text" })).toContainText("官道上的商队");
  await summary.getByRole("button", { name: "Edit summary" }).click();
  await summary.getByRole("textbox", { name: "Edit summary text" }).fill("A new digest for chapter two.");
  await summary.getByRole("button", { name: "Save summary" }).click();
  await expect.poll(() => sent(api, "PUT", `/projects/${pid}/chapter-digests/1`).length).toBe(1);
  expect(JSON.parse(sent(api, "PUT", `/projects/${pid}/chapter-digests/1`)[0].body!)).toEqual({ digest: "A new digest for chapter two." });
  expect(sent(api, "PUT", `/projects/${pid}/analysis`)).toHaveLength(0);

  await sheet(page).getByRole("tablist", { name: "Library" }).getByRole("tab", { name: "Style" }).click();
  await expect(page).toHaveURL(/#\/library\/style$/);
  await expect(sheet(page).getByRole("tabpanel", { name: "Style" })).toContainText("青年向奇幻冒险");
});
