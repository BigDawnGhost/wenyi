import { Checkbox } from "../../components/Controls/Controls";
import { Select } from "../../components/Select/Select";
import { useI18n } from "../../i18n";
import { outputPreferences, withField } from "./configDocument";
import { ConfigCard } from "./ConfigParts";
import type { ConfigEditor } from "./useConfigEditor";

/** The project's `output` section: overrides the global export preferences for this book. */
export function ExportCard({ editor, disabled }: { editor: ConfigEditor; disabled: boolean }) {
  const { t } = useI18n();
  const prefs = outputPreferences(editor.effective);
  const set = (key: string, value: unknown) => editor.change(withField(editor.effective, "output", key, value));
  return (
    <ConfigCard title={t("projectConfig.export")} meta={t("projectConfig.exportMeta")}>
      <div className="config-prefs">
        <div className="config-pref-row">
          <span>{t("projectConfig.bilingualOrder")}</span>
          <Select
            label={t("projectConfig.bilingualOrder")}
            className="config-pref-select"
            value={prefs.bilingualOrder}
            disabled={disabled}
            options={[
              { value: "target_first", label: t("projectConfig.targetFirst") },
              { value: "source_first", label: t("projectConfig.sourceFirst") },
            ]}
            onValueChange={(value) => set("bilingual_order", value)}
          />
        </div>
        <label htmlFor="config-about-page" className="config-pref-row config-pref-row--toggle" data-disabled={disabled || undefined}>
          <span>{t("projectConfig.aboutPage")}</span>
          <Checkbox
            id="config-about-page"
            asSwitch
            checked={prefs.aboutPage}
            disabled={disabled}
            onCheckedChange={(checked) => set("about_page", checked)}
          />
        </label>
        <label
          htmlFor="config-preserve-style"
          className="config-pref-row config-pref-row--toggle"
          data-disabled={disabled || undefined}
        >
          <span>{t("projectConfig.preserveStyle")}</span>
          <Checkbox
            id="config-preserve-style"
            asSwitch
            checked={prefs.preserveSourceStyle}
            disabled={disabled}
            onCheckedChange={(checked) => set("bilingual_preserve_source_style", checked)}
          />
        </label>
      </div>
    </ConfigCard>
  );
}
