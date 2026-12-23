import { useI18n } from "../../i18n";
import { Button } from "../Button/Button";
import { EmptyState } from "../EmptyState/EmptyState";
import { UiIcon } from "../UiIcon/UiIcon";
import "./NoProjectView.css";

/** The sheet while no project exists yet: one way forward, creating the first project. */
export function NoProjectView({ onCreateProject }: { onCreateProject: () => void }) {
  const { t } = useI18n();
  return (
    <div className="view no-project-view">
      <EmptyState
        icon="book"
        title={t("dashboard.noProjectsYet")}
        hint={t("shell.empty.hint")}
        action={
          <Button variant="primary" size="sm" icon={<UiIcon name="plus" className="icon--sm" />} onClick={onCreateProject}>
            {t("dashboard.createYourFirstProject")}
          </Button>
        }
      />
    </div>
  );
}
