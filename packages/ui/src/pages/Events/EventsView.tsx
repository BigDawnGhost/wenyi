import { useId, useMemo, useState } from "react";
import { api, EVENT_LIMIT } from "../../api";
import { Badge } from "../../components/Badge/Badge";
import { Button } from "../../components/Button/Button";
import { EmptyState } from "../../components/EmptyState/EmptyState";
import { ErrorNotice } from "../../components/Notice/Notice";
import { Select } from "../../components/Select/Select";
import { UiIcon } from "../../components/UiIcon/UiIcon";
import { useActiveProjectId } from "../../hooks/useActiveProject";
import { useAsync } from "../../hooks/useAsync";
import { useProgressInterval } from "../../hooks/useProgress";
import { useWorkflow } from "../../hooks/useWorkflow";
import { useI18n } from "../../i18n";
import { errorMessage } from "../../lib/error-codes";
import {
  badgeFor,
  categoryLabel,
  describeEvent,
  EVENT_CATEGORY_ORDER,
  eventCategory,
  formatEventTime,
  payloadEntries,
  type EventCategory,
} from "../../model/events";
import type { EventOut } from "../../model/types";
import "./EventsView.css";

const BATCH = 200;
/** Event refresh while a run is active; the socket only reports that something changed. */
const EVENTS_POLL_MS = 5000;

const newestFirst = (events: EventOut[] | undefined) => [...(events ?? [])].sort((a, b) => b.id - a.id);

/** One payload value as text a person can read; nested structures keep their JSON shape. */
function PayloadValue({ value }: { value: unknown }) {
  const { t } = useI18n();
  if (value === null || value === undefined || value === "") return <span className="text-faint">—</span>;
  if (typeof value === "boolean") return <>{t(value ? "data.yes" : "data.no")}</>;
  if (typeof value === "string" || typeof value === "number") return <>{String(value)}</>;
  if (Array.isArray(value) && value.every((item) => item === null || typeof item !== "object")) {
    return <>{value.map((item) => String(item ?? "—")).join(", ")}</>;
  }
  return <pre className="ev-payload__json">{JSON.stringify(value, null, 2)}</pre>;
}

/**
 * Event log: the newest events of the project's ledger, newest first, filtered by category chips
 * and exact type (asked of the server, so a rare type is not crowded out by the newest events).
 * Rows render in batches of 200; each row expands its payload as readable fields.
 */
export function EventsView() {
  const { t, locale } = useI18n();
  const projectId = useActiveProjectId();
  const enabled = Boolean(projectId);
  const { busy } = useWorkflow(projectId);
  const refetchInterval = useProgressInterval(projectId, EVENTS_POLL_MS, busy);
  const [category, setCategory] = useState<EventCategory | "all">("all");
  const [type, setType] = useState("");
  const [visible, setVisible] = useState(BATCH);
  const [openIds, setOpenIds] = useState<Set<number>>(new Set());
  const rowId = useId();

  const all = useAsync<EventOut[]>(["events", projectId, "all"], () => api.listEvents(projectId), {
    enabled,
    refetchInterval,
  });
  const typed = useAsync<EventOut[]>(["events", projectId, "type", type], () => api.listEvents(projectId, type), {
    enabled: enabled && Boolean(type),
    refetchInterval,
  });
  const source = type ? typed : all;

  const events = useMemo(() => newestFirst(all.data), [all.data]);
  const categoryCounts = useMemo(() => {
    const counts = new Map<EventCategory, number>();
    for (const event of events) {
      const key = eventCategory(event.type);
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return counts;
  }, [events]);
  const inCategory = useMemo(
    () => (category === "all" ? events : events.filter((event) => eventCategory(event.type) === category)),
    [events, category],
  );
  const types = useMemo(() => Array.from(new Set(inCategory.map((event) => event.type))).sort(), [inCategory]);
  const filtered = useMemo(() => (type ? newestFirst(typed.data) : inCategory), [type, typed.data, inCategory]);

  const reset = () => {
    setVisible(BATCH);
    setOpenIds(new Set());
  };
  const pickCategory = (next: EventCategory | "all") => {
    setCategory(next);
    setType("");
    reset();
  };
  const pickType = (next: string) => {
    setType(next);
    reset();
  };
  const toggleRow = (id: number) => {
    setOpenIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const shown = filtered.slice(0, visible);
  const loaded = (type ? typed.data : all.data)?.length ?? 0;
  const summary = type
    ? t("eventLog.totalType", { count: filtered.length, type })
    : category === "all"
      ? t("eventLog.total", { count: events.length })
      : t("eventLog.totalFiltered", { count: events.length, shown: filtered.length });

  return (
    <div className="view ev-view">
      <div className="view-fill">
        <div className="view-wrap">
          <section className="card ev-card">
            <div className="ev-card__body">
              <div className="ev-toolbar">
                <div className="ev-chips" role="group" aria-label={t("eventLog.categories")}>
                  <button
                    type="button"
                    className={`ev-chip${category === "all" ? " is-active" : ""}`}
                    aria-pressed={category === "all"}
                    onClick={() => pickCategory("all")}
                  >
                    {t("eventLog.allCategories", { count: events.length })}
                  </button>
                  {EVENT_CATEGORY_ORDER.filter((name) => (categoryCounts.get(name) ?? 0) > 0).map((name) => (
                    <button
                      key={name}
                      type="button"
                      className={`ev-chip${category === name ? " is-active" : ""}`}
                      aria-pressed={category === name}
                      onClick={() => pickCategory(name)}
                    >
                      {t("eventLog.chip", { label: categoryLabel(name, t), count: categoryCounts.get(name) ?? 0 })}
                    </button>
                  ))}
                </div>
                <Select
                  label={t("eventLog.typeFilter")}
                  className="ev-select"
                  value={type}
                  onValueChange={pickType}
                  options={[
                    { value: "", label: t("eventLog.allTypes", { count: types.length }) },
                    ...types.map((value) => ({ value, label: value })),
                  ]}
                />
              </div>

              <p className="ev-hint">
                {summary}
                {loaded >= EVENT_LIMIT ? ` ${t("eventLog.capped", { limit: EVENT_LIMIT })}` : null}
              </p>

              <ErrorNotice error={source.error ? errorMessage(source.error, t) : null} onRetry={source.reload} />

              {source.loading ? (
                <p className="text-body text-muted" role="status">{t("eventLog.loading")}</p>
              ) : source.error && !source.data ? null : events.length === 0 && !type ? (
                <EmptyState icon="clock" title={t("eventLog.empty")} />
              ) : filtered.length === 0 ? (
                <p className="ev-empty">{t("eventLog.noMatch")}</p>
              ) : (
                <>
                  <ul className="ev-list" aria-label={t("eventLog.list")}>
                    {shown.map((event) => {
                      const badge = badgeFor(event.type, t);
                      const entries = payloadEntries(event.payload);
                      const hasPayload = entries.length > 0;
                      const open = hasPayload && openIds.has(event.id);
                      const detailsId = `${rowId}-${event.id}`;
                      return (
                        <li key={event.id} className="ev-row" data-type={event.type}>
                          <button
                            type="button"
                            className="ev-summary"
                            aria-expanded={hasPayload ? open : undefined}
                            aria-controls={open ? detailsId : undefined}
                            disabled={!hasPayload}
                            onClick={() => toggleRow(event.id)}
                          >
                            <time className="ev-time text-tabular" dateTime={event.created_at ?? undefined}>
                              {formatEventTime(event.created_at, locale)}
                            </time>
                            <Badge tone={badge.tone}>{badge.label}</Badge>
                            <span className="ev-text">{describeEvent(event, t, locale)}</span>
                            {hasPayload ? (
                              <UiIcon name={open ? "chevron-down" : "chevron-right"} className="icon--sm ev-chev" />
                            ) : null}
                          </button>
                          {open ? (
                            <dl id={detailsId} className="ev-payload" aria-label={t("eventLog.details")}>
                              <div className="ev-payload__row">
                                <dt>event</dt>
                                <dd>{event.type}</dd>
                              </div>
                              {entries.map(([key, value]) => (
                                <div key={key} className="ev-payload__row">
                                  <dt>{key}</dt>
                                  <dd>
                                    <PayloadValue value={value} />
                                  </dd>
                                </div>
                              ))}
                            </dl>
                          ) : null}
                        </li>
                      );
                    })}
                  </ul>
                  <div className="ev-foot">
                    <span className="text-caption text-muted text-tabular">
                      {t("eventLog.shown", { shown: shown.length, total: filtered.length })}
                    </span>
                    {filtered.length > shown.length ? (
                      <Button variant="outline" size="sm" onClick={() => setVisible((value) => value + BATCH)}>
                        {t("eventLog.showMore")}
                      </Button>
                    ) : (
                      <span className="text-caption text-faint">{t("eventLog.allShown")}</span>
                    )}
                  </div>
                </>
              )}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
