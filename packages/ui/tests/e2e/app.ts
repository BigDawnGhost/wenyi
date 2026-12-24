import { expect, type Locator, type Page } from "@playwright/test";
import { fakeApi, pid, type FakeApi } from "../../sandbox/fixtures";

/** Shared Playwright helpers for both hosts. Hosts pass their own API origin; nothing here
 *  discovers which host it runs in. */

export interface OpenOptions {
  /** Hash route, e.g. "#/workbench/0". */
  hash?: string;
  /** Project selected on first load (the host preference); "" leaves the selection empty. */
  project?: string;
  /** Fixture-table overrides by API path. */
  overrides?: Record<string, unknown>;
  /** Interface language on first load. */
  locale?: "en" | "zh-CN";
  /** Desktop transport origin; the Web host answers under /api. */
  apiOrigin?: string;
}

/**
 * Serve fixtures, seed first-load preferences (only when unset, so a reload keeps what the page
 * saved) and open the app.
 */
export async function openApp(page: Page, options: OpenOptions = {}): Promise<FakeApi> {
  const api = await fakeApi(page, options.overrides, options.apiOrigin);
  await page.addInitScript(({ project, locale }) => {
    const seed = (key: string, value: string | undefined) => {
      if (value !== undefined && localStorage.getItem(key) === null) localStorage.setItem(key, value);
    };
    seed("wenyi.lastProject", project);
    seed("wenyi.locale", locale);
  }, { project: options.project ?? pid, locale: options.locale ?? "en" });
  await page.goto(`/${options.hash ?? ""}`);
  return api;
}

export const sheet = (page: Page) => page.getByRole("main");
export const sidebar = (page: Page) => page.getByRole("complementary", { name: "Project list" });
export const viewTabs = (page: Page) => page.getByRole("tablist", { name: "Project views" });
export const viewTab = (page: Page, name: string) => viewTabs(page).getByRole("tab", { name, exact: true });
/** A project row by name; its accessible name is the name followed by the language pair. */
export const projectRow = (page: Page, name: string, scope: Locator = sidebar(page)) =>
  scope.getByRole("button", { name: new RegExp(`^${escapeRegExp(name)} \\S+ → \\S+$`) });

/** Pick `option` from the shared Select labelled `label`, inside `scope` when given. */
export async function choose(scope: Page | Locator, label: string, option: string) {
  await scope.getByRole("combobox", { name: label, exact: true }).click();
  const page = "page" in scope ? scope.page() : scope;
  await page.getByRole("listbox", { name: label, exact: true }).getByRole("option", { name: option, exact: true }).click();
}

/** The requests `api` saw for `method` and a decoded path prefix (the query is part of the path). */
export function sent(api: FakeApi, method: string, prefix: string) {
  return api.requests.filter((request) => request.method === method && decodeURIComponent(request.path).startsWith(prefix));
}

/** Wait until the page has painted the project bar for the selected project. */
export async function ready(page: Page, projectName = "Test Book") {
  await expect(sheet(page).getByRole("heading", { level: 1, name: projectName })).toBeVisible();
}

export function escapeRegExp(value: string) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}
