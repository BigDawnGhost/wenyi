import { useI18n } from "../../i18n";
import { operationLabel } from "../../i18n/labels";
import type { ModelRoute } from "../../model/types";
import { routeProfiles } from "./configDocument";
import { ConfigCard } from "./ConfigParts";

/** The saved configuration's resolved routes, one row per model profile. Read-only. */
export function RoutesCard({ routes, dirty }: { routes: ModelRoute[]; dirty: boolean }) {
  const { t, locale } = useI18n();
  const profiles = routeProfiles(routes);
  const list = new Intl.ListFormat(locale, { type: "conjunction", style: "narrow" });
  return (
    <ConfigCard
      title={t("projectConfig.routes")}
      meta={routes.length > 0 ? t("projectConfig.routesMeta", { count: routes.length }) : undefined}
    >
      {profiles.length === 0 ? (
        <p className="config-empty">{t("projectConfig.noRoutes")}</p>
      ) : (
        <>
          {dirty ? <p className="config-empty">{t("projectConfig.routesSavedOnly")}</p> : null}
          <dl className="config-kv">
            {profiles.map((profile) => (
              <div key={profile.profile} className="config-kv__row">
                <dt className="text-code">{profile.profile}</dt>
                <dd className="config-route">
                  <span>
                    {[profile.providerKind || profile.provider, profile.model].filter(Boolean).join(" · ")}
                  </span>
                  <span className="config-route__endpoint text-code">
                    {profile.endpoint ?? t("projectConfig.defaultEndpoint")}
                  </span>
                  <span className="config-route__ops">
                    {t("projectConfig.operationCount", { count: profile.operations.length })}
                    {" · "}
                    {list.format(profile.operations.map((operation) => operationLabel(operation, t)))}
                  </span>
                  {profile.fallbacks.length > 0 ? (
                    <span className="config-route__ops">
                      {t("projectConfig.routeFallbacks", { models: list.format(profile.fallbacks) })}
                    </span>
                  ) : null}
                </dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </ConfigCard>
  );
}
