# Internationalization

Intentionally empty translations remain empty through the explicit `returnEmptyString: true` option; optional labels and sentence fragments must not display their translation keys.

English JSON files under `web/i18n/locales/en-US/` are the source locale. Other locale directories must keep the source flat keys and placeholders. They may also add the plural variants required by their language. i18next uses `keySeparator: false`, so dots are part of a key rather than nested-object separators.

The module keeps runtime code and translation files together. `locales/` contains translation JSON only, which the build publishes as static files. This layout is a project ownership convention, not an i18next requirement.

## Owners

- `languages.ts` is the source of truth for supported Web locales.
- `content-languages.ts` owns the languages offered for user content, such as knowledge Q&A and text to speech. It is independent of the interface locales.
- `locale.ts` owns canonical UI locale tags, the default locale, and input normalization.
- `language.ts` owns documentation, access-template, and date-library locale mappings.
- `metadata.ts` owns plugin/model language mappings and localized metadata selection.
- `index.ts` exports only shared configuration and the canonical UI locale type.
- `client.ts` owns client language changes and cookie persistence.
- `#i18n` exports the typed translation hooks; use it for `useLocale`.
- `instance.ts` owns the application's i18next instance. Outside React, read the current locale from `getRootI18n().language`.
- `translation.ts` owns translation outside React, such as route titles.
- `server.ts` exists only for the Marketplace server component, which its own host renders.
- `resources.ts` owns the typed namespace registry. File names use kebab case while namespaces use camel case, for example `app-debug.json` and `appDebug`.
- `locale-files.ts` owns downloading the static translation files.
- `load-resource.ts` owns loading a single namespace on demand.
- `locale-bundle.ts` owns loading every namespace of a locale at once.
- `settings.ts` owns shared i18next options.
- `web/scripts/check-i18n.js` owns locale key validation and removal of extra keys.

Do not copy the language registry into documentation. Read the current source files when adding a locale or namespace.

## Add a locale

1. Add the locale metadata to `languages.ts`.
2. Add a matching `web/i18n/locales/<locale>/` directory with every source namespace.
3. Add the required mappings in `language.ts`.
4. Keep the backend language and timezone registry in `api/constants/languages.py` aligned when the locale is accepted by backend APIs.
5. Run the complete i18n check before submitting the change.

`supportedLocales` is populated from the supported entries in `languages.ts`. `language.ts` exposes the existing `LanguagesSupported` and `I18nText` contracts.

## Remove a locale

1. Undo the steps above, and remove the locale from `api/locales/email/` and the evaluation template translations.
2. Add the code to `_REMOVED_LANGUAGES` in `api/constants/languages.py`. Stored accounts, web apps and exported DSLs keep the old code, and the backend must accept it as English instead of rejecting the request.
3. Keep the language in `content-languages.ts`. Users can still need it for their content.

## Locale selection

A nonempty locale cookie takes priority over `Accept-Language`. An unusable cookie falls back to English without consulting the header. Header negotiation preserves valid preferences and their quality order while ignoring malformed tags and wildcards.

`locale.ts` canonicalizes language tags and accepts the existing `en_US`, `zh_Hans`, and `ja_JP` spellings at input boundaries. Client language changes, saved preferences, and resource paths use supported UI tags or the English default. Share-app language overrides do not write the console locale cookie. Plugin and model metadata spellings remain separate product contracts.

## Add or change copy

Add or change the English key first, then translate it for every supported locale in the same pull request. Nothing fills in missing translations after a merge, and English text left in a locale file counts as missing. Preserve interpolation variables and markup placeholders exactly.

After changing English resources, run `pnpm i18n:generate-types` from `web/` and
commit `resources.generated.d.ts`. The script calls
[`i18next-resources-for-ts`]
with `optimize: true`; the official tool preserves string literal values for
i18next's interpolation inference and groups plural variants into base keys.
Use those base keys with `count` instead of selecting `_one` or `_other` yourself.
The project script handles namespace file names, formatting, and freshness checks.
The generated file is type-only;
runtime resource loading still uses JSON. The Web Style CI job runs
`pnpm i18n:check`, which rejects stale generated types, missing or extra keys, and
placeholders or tags that differ from English. It does not notice English text left
in a locale file or missing plural forms.

Use a plural base selector with a numeric `count`, for example
`t($ => $['accessControlDialog.members'], { count: members.length })`.
Keep `enableSelector: 'optimize'` for the large translation catalog.
Before migrating a suffixed plural selector to a base key, provide every category
returned by `Intl.PluralRules(locale).resolvedOptions().pluralCategories` in
every supported locale. A missing category fails `i18n:check` and the build, even when
`_one` and `_other` exist. The key checker permits language-specific variants
of source plural families and preserves them during `--auto-remove`; their
placeholders and tags are checked against the English `_other` variant.
i18next 27 checks interpolation parameters even when the entire options argument
is omitted. Labels translated without options use `I18nKeysWithoutVariables` to
exclude messages requiring interpolation. Plural strings without a `{{count}}`
placeholder do not infer a required count. Always supply
the runtime `count` for plural calls. Broad `SelectorParam` annotations also
widen the selected value to `string`; prefer inline selectors when parameter
inference matters. See the [official TypeScript guidance] and [plural rules].

When copy demonstrates template syntax literally, pass that syntax explicitly,
for example `{ input: '{{input}}' }`. For dynamic labels, constrain the key union
to the relevant feature rather than accepting every key in a namespace.

Run from `web/`:

```sh
pnpm i18n:check
pnpm i18n:check --file app billing --lang zh-Hans ja-JP
```

Arguments after `--file` and `--lang` are space-separated. Use `--auto-remove` only when intentionally deleting extra locale keys.

## Unused translations

Vite application builds (`pnpm -C web build`) fail when static analysis identifies
potentially unused English keys in the application module graph. CI runs the same build in Web Style. The plugin
collects original module sources before transforms and analyzes the final module
graph. Files that
are not imported by the application, including standalone tests, do
not count as usage. Type-only dependencies inform analysis but do not count as
usage themselves.

Unresolved dynamic keys protect their namespaces. The report may contain false
positives or miss unused keys; review actual usage before deleting any translations.
Findings list namespace and key; remove confirmed unused keys from all locale files
or restore their application usage. The
plugin never modifies locale files. The previous whole-project prune CLI has been
removed so there is only one definition of unused translations.

Development and test startup do not run this check.

## Locale bundles

Console, account and published app routes load every namespace of the current locale in their route `loader`, in
parallel with the page code, through `loadLocaleBundle`. A component that suspends for a late
namespace hides everything inside the nearest Suspense boundary, including content that is already
visible, so these routes must not load namespaces one by one. After the bundle has loaded,
`changeLanguage` loads the bundle of the new locale before switching. For console and account routes,
the web server also preloads the bundle of the requested locale, so it does not wait for the entry.

If a bundle fails to load, components fall back to on-demand namespaces.

Other public pages, such as sign-in and human input forms, keep loading namespaces on demand to stay
small. The auth routes request the namespaces of their first render in a route `loader`.

## Static translation files

`plugins/vite/i18n-locale-files.ts` publishes translations as JSON next to the other hashed assets,
not as JavaScript: `assets/i18n/<locale>.<hash>.json` holds every namespace, and
`assets/i18n/<locale>.<hash>/<namespace>.json` a single one. All files of a locale share one hash, so
the application carries one URL per locale instead of one per file. The development server answers
the same URLs without a hash from `locales/`.

Every locale must be complete. The build fails and lists each missing file, key, and plural form.
i18next runs without a fallback language, so no page downloads English next to its own locale.
During development, a message that is not translated yet shows its key.

Unit specs have no server to answer these requests. One that needs real translations mocks
`@/i18n/locale-files` with `@/test/locale-files`.

## On-demand resources

The application owns one i18next instance, created by `instance.ts` and kept for the whole session.
It starts with an empty resource store. Components declare their namespaces through
`useTranslation`, and a missing namespace loads through `loadI18nResource` when the component
renders. The component suspends until then, so give a feature its own Suspense boundary when it can
load after its surroundings are visible.

Client language preferences and share-app overrides own language changes after startup. A language
change reloads the namespaces requested earlier in the session; already loaded ones stay cached.
Locale-only consumers subscribe to language changes without requesting a dictionary.

The build analyzer reports route usage and checks unused keys. Its route report is diagnostic and is
not a runtime resource manifest or an allowlist.

### Namespace ownership

Keep `common` limited to shared operations, statuses, and basic controls. Navigation
and route titles belong to `navigation`; account settings, workspace members,
model providers, and the step-by-step tour own `accountSettings`,
`workspaceMembers`, `modelProvider`, and `onboarding` respectively. Model selection
copy is shared with model configuration, not owned by dataset settings.

The workflow editor keeps canvas labels, shared validation, and editor-wide hook
messages in `workflow`. Optional surfaces own `workflowGenerator`,
`workflowDebug`, `workflowHistory`, and `workflowComments`. Node configuration
families own `workflowModels`, `workflowAgent`, `workflowHumanInput`,
`workflowIntegrations`, and `workflowLogic`. Keep globally executed validation
and accessible edge labels in the core even when their keys have a node prefix;
a key prefix alone does not define a loading boundary.

Agent roster pages, selectors, and metadata use `agentRoster`; agent detail copy
stays in `agentV2`. Shared upload configuration uses `fileUpload`, and prompt/code
generation uses `appGeneration`, without requesting the complete `appDebug`
dictionary. Pages without a locale bundle load by namespace, so these boundaries
decide what they download.

Declare resources at the component that renders them. A hidden feature should not
request its dictionary just because its controller is mounted. The tour keeps its
session controller mounted and renders its translation consumer only when the
checklist, guide, or recovery prompt is visible. Preserve all existing locale
values and language-specific plural forms when moving keys.

[`i18next-resources-for-ts`]: https://github.com/i18next/i18next-resources-for-ts
[official TypeScript guidance]: https://www.i18next.com/overview/typescript
[plural rules]: https://www.i18next.com/translation-function/plurals
