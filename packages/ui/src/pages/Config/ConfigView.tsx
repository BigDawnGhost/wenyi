import { useRef } from "react";
import { api } from "../../api";
import { AutosaveNote } from "../../components/AutosaveNote/AutosaveNote";
import { ConfigTools } from "../../components/ConfigTools/ConfigTools";
import { Notice } from "../../components/Notice/Notice";
import { toast } from "../../components/Toast/Toast";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { useAsync, useInvalidate } from "../../hooks/useAsync";
import { useWorkflow } from "../../hooks/useWorkflow";
import { useI18n } from "../../i18n";
import { isErrorEnvelope } from "../../lib/error-codes";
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
 * View-switch → 配置: the active project's settings as one column of cards. Every change saves
 * itself (`PUT /projects/{pid}/config`); the floating ConfigTools key checks the models. While a
 * task runs the page is read-only, as the backend refuses the write. The "last run" cards below
 * come from the event log and describe the previous run, not the current settings.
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
  const heading = useRef<HTMLHeadingElement>(null);
  // The live run state wins; `editable` covers the moment before the run state has loaded.
  const busy = workflow.busy || (!workflow.data && config.data?.editable === false);

  const editor = useConfigEditor(pid, config.data, {
    blocked: busy,
    onStored: (value) => {
      config.setData(value);
      // Saving can change the workflow stages and the project's language direction.
      void invalidate(["workflow", pid], ["project", pid], ["projects"]);
    },
    onSaved: () => toast.success(t("projectConfig.saved")),
    onFailed: (error) => {
      // A run started meanwhile: refresh the run state so the page turns read-only.
      if (isErrorEnvelope(error) && error.code === "project_busy") {
        void invalidate(["workflow", pid], ["project", pid], ["config", pid]);
      }
    },
  });
  const check = useModelCheck(pid, config.data?.yaml);

  const formDisabled = busy || editor.yaml.unsaved;

  const header = (
    <header className="config-head">
      <h1 ref={heading} tabIndex={-1}>{t("projectConfig.title")}</h1>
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
          {editor.yaml.held && !busy ? <Notice tone="info">{t("projectConfig.yamlLocksForm")}</Notice> : null}
          <AutosaveNote edit={editor.form} blocked={busy} returnFocus={() => heading.current} />

          <StageModelsCard config={config.data} editor={editor} disabled={formDisabled} />
          <WorkflowCard editor={editor} disabled={formDisabled} />
          <ExportCard editor={editor} disabled={formDisabled} />
          <RoutesCard routes={config.data.routes} />
          <YamlCard editor={editor} savedYaml={config.data.yaml} readOnly={busy} />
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
        onCheck={() => void check.run()}
        checking={check.pending}
        disabledReason={editor.unsaved ? t("projectConfig.reason.saveFirst") : undefined}
      />
    </div>
  );
}
