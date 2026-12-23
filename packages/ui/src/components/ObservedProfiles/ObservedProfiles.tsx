import { Fragment, useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { EVENT_LIMIT } from "../../api";
import { useI18n, type MessageKey } from "../../i18n";
import { operationLabel } from "../../i18n/labels";
import type { ObservedProfile } from "../../model/types";
import { useHoverIntent } from "../../hooks/useHoverIntent";
import { UiIcon } from "../UiIcon/UiIcon";
import "./ObservedProfiles.css";

export type ObservedMetaItem = { key: "provider" | "connection" | "profile"; value: string };

const META_LABELS: Record<ObservedMetaItem["key"], MessageKey> = {
  provider: "overview.metaProvider",
  connection: "overview.metaConnection",
  profile: "overview.metaProfile",
};

/**
 * Reader-facing identity facts for one observed profile, with repeats dropped: a connection
 * named like its provider is folded into the provider, and a profile that only spells out
 * `connection/model` (or the bare model / connection / provider) adds nothing and is omitted.
 */
export function observedMetaItems(
  profile: Pick<ObservedProfile, "provider" | "connection" | "profile" | "model">,
): ObservedMetaItem[] {
  const provider = profile.provider?.trim() ?? "";
  const connection = profile.connection?.trim() ?? "";
  const model = profile.model?.trim() ?? "";
  const tier = profile.profile?.trim() ?? "";
  const items: ObservedMetaItem[] = [];

  if (provider) items.push({ key: "provider", value: provider });
  if (connection && connection !== provider) items.push({ key: "connection", value: connection });

  const tierRepeats =
    !tier ||
    tier === provider ||
    tier === connection ||
    tier === model ||
    (connection && tier === `${connection}/${model}`) ||
    (provider && tier === `${provider}/${model}`);
  if (!tierRepeats) items.push({ key: "profile", value: tier });

  return items;
}

const TIP_GAP = 8;
const EDGE = 8;

/** Places the operations popover below the stat, centred and clamped inside the viewport; flips above only when cramped below. */
export function opsTipPlacement(
  stat: { top: number; bottom: number; left: number; width: number },
  tipWidth: number,
  tipHeight: number,
  viewportWidth: number,
  viewportHeight: number,
) {
  const below = viewportHeight - stat.bottom - TIP_GAP - EDGE;
  const above = stat.top - TIP_GAP - EDGE;
  const flip = below < tipHeight && above > below;
  const top = flip ? Math.max(EDGE, stat.top - TIP_GAP - tipHeight) : stat.bottom + TIP_GAP;
  const left = Math.max(EDGE, Math.min(stat.left + stat.width / 2 - tipWidth / 2, viewportWidth - tipWidth - EDGE));
  return { top, left };
}

/**
 * Operation-count key: the only stat that reacts to the pointer. It is a raised rounded-rectangle
 * button (tonal label + caret) like the project-bar status key; hovering, focusing or clicking
 * pops a rounded popover straight below it listing every covered operation (portaled so scrolling
 * containers never clip it), flipping above only when the viewport is cramped underneath.
 */
function OperationsStat({ operations }: { operations: string[] }) {
  const { t } = useI18n();
  const { hovered, onMouseEnter, onMouseLeave, closeNow } = useHoverIntent();
  const [focused, setFocused] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [placement, setPlacement] = useState<{ top: number; left: number } | null>(null);
  const statRef = useRef<HTMLButtonElement>(null);
  const tipRef = useRef<HTMLDivElement>(null);
  const tipId = useId();
  const open = operations.length > 0 && (hovered || focused || pinned);

  const reposition = useCallback(() => {
    const stat = statRef.current;
    const tip = tipRef.current;
    if (!stat || !tip) return;
    const rect = stat.getBoundingClientRect();
    setPlacement(opsTipPlacement(rect, tip.offsetWidth, tip.offsetHeight, window.innerWidth, window.innerHeight));
  }, []);

  useLayoutEffect(() => {
    if (open) reposition();
  }, [open, reposition]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      closeNow();
      setFocused(false);
      setPinned(false);
    };
    const onScrollOrResize = () => reposition();
    document.addEventListener("keydown", onKey);
    window.addEventListener("resize", onScrollOrResize);
    window.addEventListener("scroll", onScrollOrResize, true);
    return () => {
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("resize", onScrollOrResize);
      window.removeEventListener("scroll", onScrollOrResize, true);
    };
  }, [open, reposition, closeNow]);

  // A click pins the popover open; pointer presses outside the key release the pin.
  useEffect(() => {
    if (!pinned) return;
    const onDown = (event: PointerEvent) => {
      if (!statRef.current?.contains(event.target as Node)) setPinned(false);
    };
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
  }, [pinned]);

  return (
    <>
      <button
        ref={statRef}
        type="button"
        className="obs-stat obs-stat--ops"
        aria-haspopup="true"
        aria-expanded={open}
        aria-describedby={open ? tipId : undefined}
        onClick={() => setPinned((value) => !value)}
        onMouseEnter={onMouseEnter}
        onMouseLeave={onMouseLeave}
        onFocus={(event) => setFocused(event.currentTarget.matches(":focus-visible"))}
        onBlur={() => setFocused(false)}
      >
        <strong className="text-tabular">{operations.length}</strong>
        <span className="obs-stat__label">
          {t("overview.operations")}
          <UiIcon name="chevron-down" className="obs-stat__caret" />
        </span>
      </button>
      {open
        ? createPortal(
            <div
              ref={tipRef}
              id={tipId}
              role="tooltip"
              className="obs-tip"
              style={placement ?? { visibility: "hidden" }}
            >
              <div className="obs-tip__head">{t("overview.operationsCovered", { count: operations.length })}</div>
              <div className="obs-ops">
                {operations.map((operation) => (
                  <span key={operation}>{operationLabel(operation, t)}</span>
                ))}
              </div>
            </div>,
            document.body,
          )
        : null}
    </>
  );
}

/**
 * Model-call observation card: a compact metric tile per observed profile — model identity,
 * connection facts and call count / operation count. The covered operations show in a rounded
 * popover below the operation-count key on hover, focus or click, not in a separate list.
 * `usageEvents` is how many usage events the profiles were counted from; the event log returns at
 * most `EVENT_LIMIT`, so a full page means earlier calls are not counted.
 */
export function ObservedProfiles({ profiles, usageEvents = 0 }: { profiles: ObservedProfile[]; usageEvents?: number }) {
  const { t, locale } = useI18n();
  const number = new Intl.NumberFormat(locale);
  return (
    <section className="obs-card" aria-label={t("overview.observedTitle")}>
      <div className="obs-head">
        <h2 className="card__title">{t("overview.observedTitle")}</h2>
        <span className="text-caption text-muted">{t("overview.observedSource")}</span>
      </div>
      {usageEvents >= EVENT_LIMIT ? (
        <p className="obs-note">{t("overview.observedCapped", { count: EVENT_LIMIT })}</p>
      ) : null}
      {profiles.length === 0 ? (
        <p className="obs-empty">{t("overview.observedEmpty")}</p>
      ) : (
        profiles.map((profile) => {
          const meta = observedMetaItems(profile);
          const identity = JSON.stringify([profile.profile, profile.connection, profile.provider, profile.model]);
          return (
            <article key={identity} className="obs-profile">
              <div className="obs-identity">
                <span className="obs-icon" aria-hidden="true"><UiIcon name="layers" className="icon--sm" /></span>
                <div className="obs-identity__text">
                  <strong className="obs-model">{profile.model || "—"}</strong>
                  {meta.length > 0 ? (
                    <span className="obs-sub">
                      {meta.map((item, index) => (
                        <Fragment key={item.key}>
                          {index > 0 ? <span className="obs-sub__sep" aria-hidden="true">·</span> : null}
                          <span className="obs-sub__item">
                            <span className="obs-sub__label">{t(META_LABELS[item.key])}</span>
                            <span className="obs-sub__value">{item.value}</span>
                          </span>
                        </Fragment>
                      ))}
                    </span>
                  ) : null}
                </div>
              </div>
              <div className="obs-stats">
                <div className="obs-stat">
                  <strong className="text-tabular">{number.format(profile.calls)}</strong>
                  <span>{t("overview.calls")}</span>
                </div>
                <OperationsStat operations={profile.operations} />
              </div>
            </article>
          );
        })
      )}
    </section>
  );
}
