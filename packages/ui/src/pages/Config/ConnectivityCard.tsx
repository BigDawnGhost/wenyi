import { Badge } from "../../components/Badge/Badge";
import { Select } from "../../components/Select/Select";
import { useI18n } from "../../i18n";
import { operationLabel } from "../../i18n/labels";
import type { ModelRoute } from "../../model/types";
import { checkedRoutes } from "./configDocument";
import { ConfigCard, FailureNotice, formatAt } from "./ConfigParts";
import { CHECK_SCOPES, type CheckScope, type ModelCheck } from "./useModelCheck";

/**
 * Pre-flight model check of the saved configuration (the ConfigTools zap key runs it): pick the
 * workflow, then every operation it covered is listed with the route it resolved to. A failed
 * check is one answer for the whole workflow, shown with the server's explanation.
 */
export function ConnectivityCard({ check, routes }: { check: ModelCheck; routes: ModelRoute[] }) {
  const { t, locale } = useI18n();
  const scopeLabel = (scope: CheckScope) => t(`projectConfig.scope.${scope}`);
  const reply = check.reply;
  const rows = reply?.result ? checkedRoutes(reply.result, routes) : [];
  return (
    <ConfigCard
      title={t("projectConfig.connectivity")}
      meta={
        reply
          ? t("projectConfig.checkedAt", { scope: scopeLabel(reply.scope), time: formatAt(reply.at.toISOString(), locale) })
          : t("projectConfig.connectivityMeta")
      }
    >
      <div className="config-prefs">
        <div className="config-pref-row">
          <span className="config-pref-row__text">
            <span>{t("projectConfig.checkScope")}</span>
            <span className="config-pref-row__hint">{t("projectConfig.connectivityHelp")}</span>
          </span>
          <Select
            label={t("projectConfig.checkScope")}
            className="config-pref-select"
            value={check.scope}
            disabled={check.pending}
            options={CHECK_SCOPES.map((scope) => ({ value: scope, label: scopeLabel(scope) }))}
            onValueChange={(value) => check.setScope(value as CheckScope)}
          />
        </div>
      </div>

      <div className="config-check__status">
        <p role="status" className="config-empty">
          {check.pending
            ? t("projectConfig.checking")
            : !reply
              ? t("projectConfig.connectivityEmpty")
              : reply.error
                ? t("projectConfig.checkFailed")
                : rows.length === 0
                  ? t("projectConfig.checkNone")
                  : t("projectConfig.checkPassed", { count: rows.length })}
        </p>
        {/* Outside the live region: a count that changes every second must not be announced. */}
        {check.pending ? (
          <span className="config-empty text-tabular" aria-hidden="true">
            {t("projectConfig.elapsed", { seconds: check.elapsed ?? 0 })}
          </span>
        ) : null}
      </div>
      {reply?.error ? <FailureNotice error={reply.error} /> : null}

      {rows.length > 0 ? (
        <div className="table-wrap">
          <table className="table config-check">
            <thead>
              <tr>
                <th scope="col">{t("projectConfig.column.operation")}</th>
                <th scope="col">{t("projectConfig.column.model")}</th>
                <th scope="col">{t("projectConfig.column.result")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(({ operation, route }) => (
                <tr key={operation}>
                  <td>
                    <span className="config-check__op">{operationLabel(operation, t)}</span>
                    <span className="config-check__code text-code">{operation}</span>
                  </td>
                  <td className="text-code">{String(route?.profile ?? route?.model ?? "—")}</td>
                  <td>
                    <Badge tone="success">{t("projectConfig.passed")}</Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </ConfigCard>
  );
}
