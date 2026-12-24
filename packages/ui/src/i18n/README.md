# Frontend localization

- `locales/en/` defines the canonical, typed message keys, one module per interface area
  (`shell`, `overview`, `eventLog`, `workbench`, `library`, `exportView`, `projectConfig`,
  `globalSettings`); `locales/zh-CN/` mirrors it file for file. Each area's keys start with the
  area name. `legacy.ts` holds keys the backend sends or older helpers still read (errors,
  progress stages, statuses, operation labels); prune it, do not grow it.
- `catalog.ts` registers languages and creates translators with English fallback and named interpolation.
- `index.ts` exposes `useI18n()` for reactive components, `translate()` for non-React helpers, and the browser preference store.
- `DocumentLanguage.tsx` keeps the document language and title in sync.
- `labels.ts` maps known backend identifiers to interface messages without changing submitted identifiers or custom labels.

```tsx
const { t, locale, setLocale } = useI18n();
return <span>{t("glossary.selectedCount", { count: selected.size })}</span>;
```

Add new messages to the area module in both `locales/en/` and `locales/zh-CN/`. Use semantic keys, whole sentences, and descriptive interpolation
names such as `{count}` or `{name}`. Numeric interpolation uses `Intl.NumberFormat`; dates should
use the selected `locale`. React renders messages as text, including substituted values; do not
insert translated HTML. For new plural-sensitive wording, add locale-aware plural handling instead
of concatenating a noun onto a count. Existing count messages use labels where possible.

Keep lookup tables as message keys, or evaluate translations during rendering. Do not translate
module-level constants once at import time: those values would remain stale after switching languages.
Call `useI18n()` in each component that renders translated text so it subscribes to preference changes.

## Adding a language

1. Add a locale folder under `locales/` with one module per area, using `locales/en/` as the
   canonical message-key list, and an `index.ts` that merges them.
2. Type each module with `satisfies Record<keyof typeof en, string>` and preserve every interpolation name.
3. Register its BCP 47 code, native language name, and dictionary in `catalog.ts`. The selector
   and `Locale` type derive from this registry; no component changes are needed.
4. Run typecheck, build, unit tests and Playwright tests for both Web and Desktop. `catalog.test.ts`
   checks area prefixes, duplicate keys, matching keys and interpolation parameters.

Unsupported saved locale codes use English. Cross-tab changes use the browser storage event;
storage errors retain the selection in memory for the session.

UI language is separate from book language. Preserve user content, backend identifiers, server errors,
and live log text. See [interface language](../../../../docs/guide/workspace.md#interface-language),
the [catalog test](catalog.test.ts) and the Web and Desktop browser suites under
`apps/web/tests/` and `apps/desktop/frontend/tests/`.
