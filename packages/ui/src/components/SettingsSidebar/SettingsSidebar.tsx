import { hashFor, type SettingsSectionId } from "../../hooks/useRoute";
import { useI18n } from "../../i18n";
import { UiIcon } from "../UiIcon/UiIcon";
import type { SettingsSectionLink } from "./sections";
import "../ProjectSidebar/ProjectSidebar.css";
import "./SettingsSidebar.css";

/**
 * Left sidebar while the global settings are open: it takes the project list's place, lists the
 * settings sections as links, and carries a Back key at its foot that returns to the project
 * view the person came from. Same card, rows and foot as the project sidebar.
 */
export function SettingsSidebar({
  sections,
  active,
  onBack,
}: {
  sections: readonly SettingsSectionLink[];
  active: SettingsSectionId;
  onBack: () => void;
}) {
  const { t } = useI18n();
  return (
    <aside className="project-sidebar settings-sidebar" aria-label={t("settings.title")}>
      <div className="project-sidebar__head">
        <span className="project-sidebar__title">{t("settings.title")}</span>
      </div>
      <nav className="project-sidebar__nav" aria-label={t("navigation.settings")}>
        <ul className="project-sidebar__list">
          {sections.map((section) => {
            const current = section.id === active;
            return (
              <li key={section.id} className="project-sidebar__row" data-active={current ? "true" : undefined}>
                <a
                  className="project-sidebar__item settings-sidebar__item"
                  href={hashFor({ name: "settings", section: section.id })}
                  aria-current={current ? "page" : undefined}
                  data-section={section.id}
                >
                  <span className="project-sidebar__icon" aria-hidden="true">
                    <UiIcon name={section.icon} className="icon--sm" />
                  </span>
                  <span className="project-sidebar__main settings-sidebar__main">
                    <span className="project-sidebar__name">{section.label}</span>
                  </span>
                </a>
              </li>
            );
          })}
        </ul>
      </nav>
      <div className="project-sidebar__foot">
        <button type="button" className="project-sidebar__settings" onClick={onBack}>
          <UiIcon name="chevron-left" className="icon--sm" />
          <span>{t("navigation.back")}</span>
        </button>
      </div>
    </aside>
  );
}
