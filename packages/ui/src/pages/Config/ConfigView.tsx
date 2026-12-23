import { api } from "../../api";
import { ConfigTools } from "../../components/ConfigTools/ConfigTools";
import { Notice } from "../../components/Notice/Notice";
import { toast } from "../../components/Toast/Toast";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { useAsync, useInvalidate } from "../../hooks/useAsync";
import { useWorkflow } from "../../hooks/useWorkflow";
import { useI18n } from "../../i18n";
import { errorMessage, isErrorEnvelope } from "../../lib/error-codes";
import type { ObservedConfig, ProjectConfig } from "../../model/types";
import { FailureNotice, openGlobalSettings } from "./ConfigParts";
import { ConnectivityCard } from "./ConnectivityCard";
import { ExportCard } from "./ExportCard";
import { RoutesCard } from "./RoutesCard";
import { RunEvidence } from "./RunEvidence";
import { StageModelsCard } from "./StageModelsCard";
import { useConfigEditor } from "./useConfigEditor";
import { useModelCheck } from "./useModelCheck";
import { WorkflowCard } from "./WorkflowCard";
import { YamlCard } from "./YamlCard";
import "./ConfigView.css";

/**
 * View-switch → 配置: the active project's settings as one column of cards. Structured controls
 * and the YAML editor edit a draft that the floating ConfigTools keys discard, check or save
 * (`PUT /projects/{pid}/config`). While a task runs the page is read-only, as the backend refuses
 * the write. The "last run" cards below come from the event log and describe the previous run,
 * not the current settings.
 */
export function ConfigView() {
  const { t } = useI18n();
  const pid = useActiveProjectId();
  const invalidate = useInvalidate();
  const config = useAsync<ProjectConfig>(["config", pid], () => api.getConfig(pid), { enabled: Boolean(pid) });
  const observed = useAsync<ObservedConfig>(["events", pid, "observed-config"], () => api.observedConfig(pid), {
    enabled: Boolean(pid),
  });
  const workflow = useWorkflow(pid);

  const editor = useConfigEditor(pid, config.data, {
    onSaved: (value) => {
      config.setData(value);
      // Saving can change the workflow stages and the project's language direction.
      void invalidate(["workflow", pid], ["project", pid], ["projects"]);
      toast.success(t("projectConfig.saved"));
    },
    onFailed: (error) => {
      toast.error(errorMessage(error, t));
      // A run started meanwhile: refresh the run state so the page turns read-only.
      if (isErrorEnvelope(error) && error.code === "project_busy") {
        void invalidate(["workflow", pid], ["project", pid], ["config", pid]);
      }
    },
  });
  const check = useModelCheck(pid, config.data?.yaml);

  // The live run state wins; `editable` covers the moment before the run state has loaded.
  const busy = workflow.busy || (!workflow.data && config.data?.editable === false);
  const formDisabled = busy || editor.saving || editor.yamlDirty;
  const save = () => void editor.save();

  const header = (
    <header className="config-head">
      <h1>{t("projectConfig.title")}</h1>
      {editor.dirty || editor.saving ? (
        <span className="card__meta" role="status">
          {t(editor.saving ? "projectConfig.saving" : "projectConfig.unsaved")}
        </span>
      ) : null}
    </header>
  );

  if (!config.data) {
    return (
      <div className="view view--tools config-view">
        <div className="view-scroll">
          <div className="view-wrap config-wrap">
            {header}
            {config.loading ? (
              <p className="text-body text-muted" role="status">
                {t("projectConfig.loading")}
              </p>
            ) : (
              <FailureNotice error={config.error} onRetry={config.reload} />
            )}
          </div>
        </div>
      </div>
    );
  }

  const disabledSave = busy
    ? t("projectConfig.reason.busy")
    : !editor.dirty
      ? t("projectConfig.reason.noChanges")
      : undefined;

  return (
    <div className="view view--tools config-view">
      <div className="view-scroll">
        <div className="view-wrap config-wrap">
          {header}
          <p className="config-precedence">
            {t("projectConfig.precedence")}{" "}
            <button type="button" className="link" onClick={openGlobalSettings}>
              {t("projectConfig.openGlobal")}
            </button>
          </p>
          {busy ? <Notice tone="info">{t("projectConfig.readOnlyBusy")}</Notice> : null}
          {editor.yamlDirty && !busy ? <Notice tone="info">{t("projectConfig.yamlLocksForm")}</Notice> : null}
          {editor.failure && !editor.failure.fromYaml ? (
            <FailureNotice error={editor.failure.error} onRetry={busy ? undefined : save} />
          ) : null}

          <StageModelsCard config={config.data} editor={editor} disabled={formDisabled} />
          <WorkflowCard editor={editor} disabled={formDisabled} />
          <ExportCard editor={editor} disabled={formDisabled} />
          <RoutesCard routes={config.data.routes} dirty={editor.dirty} />
          <YamlCard editor={editor} readOnly={busy} onRetry={save} />
          <ConnectivityCard check={check} routes={config.data.routes} />

          <RunEvidence
            observed={observed.data}
            loading={observed.loading}
            error={observed.error}
            onRetry={observed.reload}
          />
        </div>
      </div>

      <ConfigTools
        discard={{
          onPress: editor.discard,
          disabledReason: editor.saving
            ? t("projectConfig.reason.saving")
            : !editor.dirty
              ? t("projectConfig.reason.noChanges")
              : undefined,
        }}
        check={{
          onPress: () => void check.run(),
          busy: check.pending,
          disabledReason: editor.dirty || editor.saving ? t("projectConfig.reason.saveFirst") : undefined,
        }}
        save={{ onPress: save, busy: editor.saving, disabledReason: editor.saving ? undefined : disabledSave }}
      />
    </div>
  );
}
