import type { Project, ProjectDetail } from "../../model/types";
import { CreateProjectPanel } from "../CreateProjectPanel/CreateProjectPanel";
import { DeleteProjectPanel } from "../DeleteProjectPanel/DeleteProjectPanel";

/** The project dialogs: create (sidebar dashed row) and delete (a row's ⋯ menu). */
export type ProjectActionRequest = { kind: "delete"; project: Project } | { kind: "create" } | null;

/**
 * Hosts the project dialogs beside the sheet. Export and configuration are project views, so the
 * ⋯ menu navigates to them instead of opening a dialog here.
 */
export function ProjectActionModals({
  request,
  onClose,
  onCreated,
}: {
  request: ProjectActionRequest;
  onClose: () => void;
  onCreated: (project: ProjectDetail) => void;
}) {
  if (!request) return null;
  if (request.kind === "create") return <CreateProjectPanel open onClose={onClose} onCreated={onCreated} />;
  return <DeleteProjectPanel key={request.project.id} project={request.project} open onClose={onClose} />;
}
