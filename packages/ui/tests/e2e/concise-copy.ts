import { expect, test } from "@playwright/test";
import { createTranslator } from "../../src/i18n/catalog";
import { chapter, fakeApi, pid, project, workflow } from "../../sandbox/fixtures";


/** Whether the Desktop host must keep running this suite as well.
 *
 * Its register signature takes `exportAction`, and the Desktop host passes "saveAs" so the export control asserts native saving rather than a browser download. It is the only place that copy split is checked.
 */
export const desktopHostSensitive = true;

export function registerTests(
  { apiOrigin, exportAction = "download" }: { apiOrigin?: string; exportAction?: "download" | "saveAs" } = {},
) {
for (const locale of ["en", "zh-CN"] as const) {
  const t = createTranslator(locale);

  test.describe(`concise interface copy in ${locale}`, () => {
    test.beforeEach(async ({ page }, info) => {
      await page.addInitScript((locale) => {
        localStorage.setItem("wenyi.locale", locale);
      }, locale);
      await fakeApi(page, {}, apiOrigin);
    });

    test("page headers omit redundant introductions and keep model management", async ({
      page,
    }) => {
      const routes = [
        ["/", t("dashboard.myProjects")],
        ["/settings", t("settings.sectionGeneral")],
        [`/projects/${pid}/glossary`, t("common.glossary")],
        [`/projects/${pid}/review`, t("common.wholeBookReview")],
        [`/projects/${pid}/events`, t("common.eventLog")],
        [`/projects/${pid}/settings`, t("common.projectSettings")],
        [`/projects/${pid}/export`, t("export.exportTranslation")],
        [`/projects/${pid}/style`, t("common.styleSynopsis")],
        [`/projects/${pid}/contents`, t("contents.title")],
        [`/projects/${pid}/proofreading`, t("progress.manualProofreading")],
      ];
      for (const [path, title] of routes) {
        await page.goto(path);
        const header = page.locator('[data-slot="page.header"]');
        await expect(header.getByRole("heading", { name: title, exact: true }))
          .toBeVisible();
        await expect(header.locator("p")).toHaveCount(0);
      }
      await page.goto(`/projects/${pid}/settings`);
      const manageModels = page.getByRole("link", {
        name: t("settings.manageGlobalModels"),
        exact: true,
      });
      await expect(manageModels).toHaveAttribute("href", "/settings/providers");
      await expect(manageModels).toHaveText(t("settings.manageGlobalModels"));
    });

    test("workflow shows its phase rather than a task label or a step checklist", async ({
      page,
    }) => {
      let kind = "translation";
      await page.route(`**/projects/${pid}/workflow`, (route) =>
        route.fulfill({ json: { ...workflow, kind, status: "running", progress: null } }),
      );
      for (const [task, current] of [
        ["parse", 0],
        ["prepare", 0],
        ["translation", 1],
        ["review", 2],
      ] as const) {
        kind = task;
        await page.goto(`/projects/${pid}`);
        const panel = page.getByRole("region", { name: t("workflowPanel.currentWorkflow") });
        const phases = panel.getByRole("listitem");
        await expect(phases).toHaveCount(3);
        await expect(phases.nth(current)).toHaveAttribute("aria-current", "step");
        // The phase names the work; the task kind is not repeated as a heading.
        await expect(panel).not.toContainText(t("workflowPanel.bookTranslation"));
        await expect(panel).not.toContainText(t("common.wholeBookReview"));
        await expect(panel.locator("details")).toHaveCount(0);
      }
    });

    test("dialogs retain named controls without redundant descriptions", async ({
      page,
    }) => {
      await page.goto("/projects/new");
      const creation = page.getByRole("dialog", {
        name: t("common.createProject"),
        exact: true,
      });
      await expect(creation).toBeVisible();
      await expect(creation).not.toHaveAttribute("aria-describedby");
      await expect(creation.getByLabel(t("createProject.projectName")))
        .toBeVisible();
      await expect(creation.getByRole("switch", { name: t("createProject.prepareSource") }))
        .toBeVisible();
      // Controls carry their own names; there is no explanatory prose under them.
      await expect(creation.locator("p")).toHaveCount(0);

      await page.goto(`/projects/${pid}/proofreading/0`);
      await page.getByTestId("translation-text").click({ button: "right" });
      await page.getByRole("menuitem", {
        name: t("review.editTranslation"),
        exact: true,
      }).click();
      const editor = page.getByRole("dialog", {
        name: t("proofreading.paragraphEditor"),
        exact: true,
      });
      await expect(editor).toBeVisible();
      await expect(editor.locator("header p")).toHaveCount(0);
      await expect(editor).not.toHaveAttribute("aria-describedby");
      await expect(editor.getByRole("tab", {
        name: t("proofreading.changeHistory"),
        exact: true,
      })).toBeVisible();
      await expect(editor.getByRole("button", {
        name: t("review.saveTranslation"),
        exact: true,
      })).toBeVisible();
    });

    test("export history keeps its retention warning when empty or populated", async ({
      page,
    }, info) => {
      let populated = false;
      await page.route(`**/projects/${pid}/exports`, (route) =>
        route.fulfill({
          json: populated
            ? Array.from({ length: 7 }, (_, index) => ({
                id: 7 - index,
                project_id: pid,
                format: "txt",
                status: "done",
                size: 100,
                created_at: "2026-09-17T12:00:00Z",
                options: {},
              }))
            : [],
        }),
      );
      const notice = page.getByText(
        locale === "zh-CN"
          ? "仅保留最近 5 份导出文件，请及时保存到其他位置。"
          : "Only the latest 5 exports are kept. Save files elsewhere to keep them.",
        { exact: true },
      );
      await page.goto(`/projects/${pid}/export`);
      await expect(page.getByText(t("export.noExportsYet"), { exact: true }))
        .toBeVisible();
      await expect(notice).toBeVisible();

      populated = true;
      await page.reload();
      await expect(notice).toBeVisible();
      await expect(page.getByRole("button", {
        name: t(exportAction === "saveAs" ? "export.saveAs" : "export.download"),
        exact: true,
      })).toHaveCount(5);
    });

    test("review explains its translation prerequisite until all chapters are done", async ({
      page,
    }) => {
      let translated = false;
      await page.route(`**/projects/${pid}`, (route) =>
        route.fulfill({ json: { ...project, status: "paused" } }),
      );
      await page.route(`**/projects/${pid}/workflow`, (route) =>
        route.fulfill({ json: { ...workflow, status: "paused" } }),
      );
      await page.route(`**/projects/${pid}/chapters`, (route) =>
        route.fulfill({
          json: [
            chapter,
            { ...chapter, index: 1, status: translated ? "done" : "pending" },
          ],
        }),
      );
      const notice = page.getByText(
        locale === "zh-CN"
          ? "完成全部章节翻译后可审校。"
          : "Complete all chapter translations before running review.",
        { exact: true },
      );
      const start = page.getByRole("button", {
        name: t("review.runWholeBookReview"),
        exact: true,
      });
      await page.goto(`/projects/${pid}/review`);
      await expect(page.getByText(t("review.noReviewYet"), { exact: true }))
        .toBeVisible();
      await expect(notice).toBeVisible();
      await expect(start).toHaveCount(0);

      translated = true;
      await page.reload();
      await expect(start).toBeVisible();
      await expect(notice).toHaveCount(0);
    });

    test("glossary import states its supported formats and required CSV headers", async ({
      page,
    }) => {
      await page.goto(`/projects/${pid}/glossary`);
      await page.getByRole("button", {
        name: t("glossary.import"),
        exact: true,
      }).click();
      const dialog = page.getByRole("dialog", {
        name: t("glossary.importTerms"),
        exact: true,
      });
      await expect(dialog.getByText(
        locale === "zh-CN"
          ? "支持 CSV 或 JSON，最大 5 MiB。CSV 需包含 source、target 列头。"
          : "CSV or JSON, up to 5 MiB. CSV requires source and target headers.",
        { exact: true },
      )).toBeVisible();
      await expect(dialog.locator('input[type="file"]'))
        .toHaveAttribute("accept", ".csv,.json");
      await expect(dialog.getByRole("button", {
        name: t("glossary.chooseFile"),
        exact: true,
      })).toBeVisible();
    });

    test("YAML summaries omit static help but retain unsaved changes", async ({
      page,
    }) => {
      for (const path of ["/settings/advanced", `/projects/${pid}/settings`]) {
        await page.goto(path);
        const summary = page.getByRole("heading", { name: t("settings.advancedYamlConfiguration") });
        await expect(summary).toHaveText(t("settings.advancedYamlConfiguration"));
        await page.getByRole("textbox", {
          name: t("settings.advancedYamlConfiguration"),
          exact: true,
        }).fill("{}");
        await expect(page.getByRole("button", {
          name: t("settings.applyYaml"),
          exact: true,
        })).toBeEnabled();
      }
    });
  });
}
}
