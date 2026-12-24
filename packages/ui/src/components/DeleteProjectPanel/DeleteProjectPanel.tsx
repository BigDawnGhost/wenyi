import { useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, isProjectBusy } from "../../api";
import { useI18n } from "../../i18n";
import type { Project } from "../../model/types";
import { forgetDrafts } from "../../hooks/useAutosave";
import { reconcileActiveProject, selectableProjectIds } from "../../hooks/useActiveProject";
import { Button } from "../Button/Button";
import { Dialog } from "../Dialog/Dialog";
import { ErrorNotice } from "../Notice/Notice";
import { UiIcon } from "../UiIcon/UiIcon";
import "./DeleteProjectPanel.css";

/** Where focus lands once the deleted row is gone: the selected project row, else the create row. */
function sidebarFocusTarget(): HTMLElement | null {
  return (
    document.querySelector<HTMLElement>('.project-sidebar__item[aria-current="true"]') ??
    document.getElementById("create-project-trigger")
  );
}

/**
 * Two-step delete for a sidebar project: a lead heading row with the target project tucked under
 * the lead and the irreversible-consequence block, then the completed state. A failed deletion
 * stays on the confirmation with the reason so it can be retried; a project with an active run
 * cannot be deleted until the run stops.
 */
export function DeleteProjectPanel({ project, open, onClose }: { project: Project; open: boolean; onClose: () => void }) {
  const { t } = useI18n();
  const client = useQueryClient();
  const [deleting, setDeleting] = useState(false);
  const [done, setDone] = useState(false);
  const [failure, setFailure] = useState<unknown>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const busy = isProjectBusy(project.status);

  const confirm = async () => {
    if (deleting || busy) return;
    setDeleting(true);
    setFailure(null);
    try {
      await api.deleteProject(project.id);
      // Drop every cached read and open edit of the deleted project, then settle the selection elsewhere.
      client.removeQueries({ predicate: (query) => query.queryKey[1] === project.id });
      forgetDrafts(client, project.id);
      const listed = client.getQueryData<Project[]>(["projects"]);
      if (listed) {
        const remaining = listed.filter((item) => item.id !== project.id);
        client.setQueryData<Project[]>(["projects"], remaining);
        reconcileActiveProject(selectableProjectIds(remaining));
      }
      void client.invalidateQueries({ queryKey: ["projects"] });
      setDone(true);
      requestAnimationFrame(() => closeRef.current?.focus());
    } catch (error) {
      setFailure(error);
    } finally {
      setDeleting(false);
    }
  };

  const langPair =
    project.source_lang || project.target_lang
      ? `${(project.source_lang ?? "—").toUpperCase()} → ${(project.target_lang ?? "—").toUpperCase()}`
      : "";

  return (
    <Dialog
      open={open}
      title={t("dashboard.deleteAction")}
      onClose={onClose}
      width={440}
      initialFocus={cancelRef}
      returnFocus={sidebarFocusTarget}
      footer={
        done ? (
          <Button ref={closeRef} variant="primary" size="sm" onClick={onClose}>{t("shell.delete.close")}</Button>
        ) : (
          <>
            {/* Dismissing does not stop a deletion already sent, so the label promises nothing more. */}
            <Button ref={cancelRef} variant="outline" size="sm" onClick={onClose}>{t("common.cancel")}</Button>
            <Button variant="danger" size="sm" busy={deleting} disabled={busy} onClick={() => void confirm()}>
              {t("shell.delete.confirm")}
            </Button>
          </>
        )
      }
    >
      <div className="delete-panel">
        <div className="delete-panel__top" data-tone={done ? "done" : "danger"}>
          <span className="delete-panel__mark" data-tone={done ? "done" : "danger"} aria-hidden="true">
            <UiIcon name={done ? "check" : "alert"} />
          </span>
          <div className="delete-panel__heading">
            <p className="delete-panel__lead" role={done ? "status" : undefined}>
              {done ? t("dashboard.projectDeleted", { name: project.name }) : t("shell.delete.lead")}
            </p>
            {done ? null : (
              <div className="delete-panel__target">
                <span className="delete-panel__book" aria-hidden="true"><UiIcon name="book" className="icon--sm" /></span>
                <span className="delete-panel__target-text">
                  <span className="delete-panel__name">{project.name}</span>
                  {langPair ? <span className="delete-panel__meta">{langPair}</span> : null}
                </span>
              </div>
            )}
          </div>
        </div>

        {done ? null : (
          <>
            {busy ? <p className="delete-panel__busy" role="status">{t("shell.delete.busy")}</p> : null}
            <ErrorNotice error={failure} />
            <div className="delete-panel__warn">
              <p className="delete-panel__warn-title">{t("shell.delete.warnTitle")}</p>
              <ul className="delete-panel__list">
                <li>{t("shell.delete.consequenceData")}</li>
                <li>{t("shell.delete.consequenceGlossary")}</li>
              </ul>
            </div>
          </>
        )}
      </div>
    </Dialog>
  );
}
