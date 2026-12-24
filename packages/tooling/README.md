# Repository Tooling

Vite+ provides the primary static check through `vp check`, which combines Oxfmt formatting, Oxlint code-quality rules, and TypeScript diagnostics for the files Oxlint checks. Each package's `type-check` script still runs its full tsconfig scope separately. The root command also runs ESLint for non-code file types that Oxlint cannot parse.

`@dify/tooling` is the private workspace package that owns JS/TS linting, formatting,
custom rules, and dead-code tooling. Edit the implementations here:

- `repository.config.ts`: repository Vite+ lint, format, staged checks, and cached check task.
- `ignores.ts`, `lint.config.ts`, `lint/`, `eslint.ts`, and `tsslint.config.ts`: shared ignore patterns (`ignores.ts`), domain-split Oxlint modules (`lint/{a11y,base,governance,react,restrictions,styling-contracts,typescript}.ts` assembled in `lint.config.ts`), ESLint config, and TSSLint config.
- `plugins/`: custom rules, their fixtures, and tests.
- `knip.config.ts`, `a11y.config.ts`, `oxlint.unused.config.json`, and `scripts/`: targeted checks.
- `package.json`: plugin dependencies and the tooling package's test and type-check scripts.

The root `vite.config.ts`, `eslint.config.mjs`, `knip.config.ts`, and
`web/tsslint.config.ts` are discovery entry points. Globs and suppression paths
remain relative to the repository or Web project as before. The Oxlint suppression
baseline stays at the root for automatic discovery by both `vp check` and `vp lint`.
ESLint and Knip remain root dev dependencies; the TSSLint CLI remains a Web dev dependency.
Their existing scripts call the dependency CLIs directly. Tooling declares ESLint and Knip
as peers for its configuration and rule tests. Vite+ remains a direct dependency of
packages that use its build, dev, or test commands.
Python rule configurations and dependencies remain with their existing projects;
the shared staged configuration continues to invoke their existing commands.

Run the tooling tests with `vp run @dify/tooling#test run`. CI runs them in TS Common.
The tests use Node and do not load Web's application mocks.

## Check

Run the complete repository check from the root before committing or pushing:

```sh
vp run -w check
```

Apply safe fixes before running the same checks:

```sh
vp run -w check:fix
```

CI and local development use the same root `vite.config.ts` configuration.

The root `check` script delegates to the `check:cached` Vite Task. Formatting and linting
reuse successful results when their tracked inputs are unchanged. The task runs
`vp check --continue-on-error`, so one run reports formatting, lint, and type errors together.
`CI`, `NODE_ENV`, and `TAILWIND_CANONICAL_CLASSES` are included in the cache key;
check results never restore files into the working tree. Fix commands remain uncached.
To force a fresh check, run `vp run -w --no-cache check`.

The TS Common CI job restores the task cache after dependency installation and saves
it after a successful check. This is separate from the package-manager cache in
`setup-web`. When evaluating CI performance, compare cache transfer time with the
time saved in the Vite Task summary.

Reuse successful checks for the same final changes. Repeat or expand checks only when subsequent edits, failures, or unresolved concerns require it.

To narrow formatting and linting, pass paths directly to Vite+:

```sh
vp check web/app/components packages/dify-ui/src/button
vp check --fix web/app/components packages/dify-ui/src/button
```

`--fix` applies only safe fixes. Oxlint reports fixes that can change behavior as
suggestions; apply them with `--fix-dangerously` on a narrow path and review the diff
before committing:

```sh
vp check --fix-dangerously packages/dify-ui/src/button
```

Run only the Web JSX accessibility rules for selected files or directories with
`lint:a11y`. Quote paths that contain shell metacharacters such as parentheses:

```sh
vp run dify-web#lint:a11y 'app/(console)/app/[appId]/layout.tsx'
```

Use dependency mode to resolve an entry file's transitive local imports, including path aliases,
re-exports, and dynamic imports, and then lint the resulting JSX and TSX files:

```sh
vp run dify-web#lint:a11y --deps 'app/(console)/app/[appId]/layout.tsx'
```

This is a local page-scoped diagnostic. The repository-wide accessibility rule baseline remains owned by `packages/tooling/lint/a11y.ts` (re-exported via `packages/tooling/lint.config.ts`) and enforced by `vp check`.

Run the ESLint fallback separately when targeting JSON, JSONC, JSON5, YAML, or Markdown:

```sh
vp run -w lint:eslint package.json pnpm-workspace.yaml web/docs
vp run -w lint:eslint:fix package.json pnpm-workspace.yaml web/docs
```

Oxlint's scope uses `codeLintIgnores` from `packages/tooling/ignores.ts`, and ESLint's scope uses global ignores in `packages/tooling/eslint.ts`. Each package's `tsconfig.json` defines its type-check scope.

The primary rule baseline is assembled in `packages/tooling/lint.config.ts` from modular domains under `packages/tooling/lint/` and wired into root `vite.config.ts`. Top-level `categories.correctness` enables Oxlint's native correctness rules (including native `node/no-top-level-await` and native `react/*` React/Compiler rules), while `jsPlugins` (`@shadcn/lint`, `@tanstack/eslint-plugin-query`, `eslint-plugin-better-tailwindcss`, `dify`, `eslint-react` for rules without native equivalents, `eslint-plugin-no-barrel-files`, `node-js`, `eslint-plugin-perfectionist`, and `eslint-plugin-regexp`) cover remaining rules. Enable new rules intentionally after reviewing existing violations rather than importing upstream presets wholesale.

The Tailwind plugin always loads. `better-tailwindcss/enforce-logical-properties` enforces
logical inline-direction classes in Web and Dify UI; block-axis, sizing, explicit direction,
physical swipe, and centering exceptions remain physical. Besides `className`, it checks variables
and props named `*ClassName`; `handleClassName` props stay physical because React Flow places handles
by physical side. Dify UI is migrated without a baseline;
existing Web findings use the per-file bulk suppressions described below.

Migrate with scoped `vp lint --fix <paths>` and `vp fmt <paths>`. Autofix also rewrites suppressed
classes, so review caller overrides and the suppression diff. CSS modules, inline styles, and
dynamic classes need separate review.

Canonical-class cleanup remains optional: `vp run -w lint:tailwind` and
`vp run -w lint:tailwind:fix` additionally enable `better-tailwindcss/enforce-canonical-classes`
at warning level, using `web/app/styles/globals.css` and a 16px root font size.

The non-code baseline and its repository-wide file scope live in `packages/tooling/eslint.ts`. ESLint checks JSON, JSONC, JSON5, YAML, and Markdown only. The configuration globally ignores JavaScript, JSX, TypeScript, TSX, and declaration files; a comment-only inventory records the removed code checks as a migration tradeoff. It does not import or depend on the Antfu ESLint config.

### Type-aware Linting

The root configuration enables `typeAware` and `typeCheck`, so `vp check` and `vp lint` run type-aware rules and report TypeScript compiler diagnostics, including for path-scoped runs. All TypeScript files across the monorepo enforce `typescript/no-deprecated` and the core type-aware correctness suite (`no-floating-promises`, `no-misused-promises`, `no-unnecessary-type-assertion`, `switch-exhaustiveness-check`, etc.), while `packages/dify-ui` and `sdks/nodejs-client` also enforce the strict `no-unsafe-*`, `require-await`, and `unbound-method` rules; legacy `web/` counts remain baselined in `oxlint-suppressions.json`. These diagnostics cover only files inside Oxlint's scope (`packages/contracts/**`, declaration files, and other `ignorePatterns` entries are skipped); run a package's `type-check` script for its full tsconfig scope, for example `vp run dify-web#type-check`.

Vite+ runs type-aware rules through the `tsrs-lint` executable from the tsrs version it depends on. `publicHoistPattern` in `pnpm-workspace.yaml` exposes that same tsrs to the `type-check` scripts, so both paths use one checker build and upgrading Vite+ upgrades both. The `fumadocs-typescript>typescript` override replaces its official TypeScript 7.1 dependency with tsrs; update that version together with Vite+ so only one tsrs is installed.

Run tsrs for the root tooling configuration and all workspace packages with:

```sh
vp run -r type-check
```

The TS Common CI job runs this command after the static check to cover the files outside Oxlint's scope.

Type checks use upstream TypeScript defaults; keep default mode rather than `--fast`, whose optimizations can change diagnostics.

The shared `packages/tsconfig/base.json` enforces erasable TypeScript syntax through
`erasableSyntaxOnly`. Root tooling and TypeScript packages inherit this contract; enum
declarations, runtime namespaces, parameter properties, and import assignments are checked
by the compiler without a separate lint plugin.

The web package runs TSSLint solely for `react-x/no-leaked-conditional-rendering` (which requires TypeScript type information inside a JS ESLint rule); native Oxlint enforces `typescript/no-unnecessary-type-assertion`:

```sh
vp run dify-web#lint:tss
```

### Bulk Suppressions

Existing Oxlint error diagnostics are tracked in the root `oxlint-suppressions.json` baseline. Oxlint reports newly added errors beyond that per-file rule baseline. ESLint has no bulk-suppression baseline. Warnings remain visible and do not fail the normal lint command.

The bulk-suppression flags are available in the bundled Oxlint version but are currently hidden from `vp lint --help`. Run them from the repository root so every package uses the same baseline:

```sh
vp run -w lint:oxlint --suppress-all
vp run -w lint:oxlint --prune-suppressions
```

The Oxc editor extension does not yet apply the bulk-suppression baseline, so the editor may still display findings that the CLI suppresses.

### Known Migration Gaps

ESLint is intentionally limited to non-code files. The remaining limitations and accepted migration tradeoffs are:

| Area                     | Current status                                                                                                                                                                                                   |
| ------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Code-only fallback rules | ESLint globally ignores all code files. Six core fallback rules, JS `dot-notation`, and other code-only ESLint checks are listed only in comments rather than executable configuration.                          |
| Declaration files        | Oxlint excludes declaration files and ESLint no longer processes code. The former 223-rule declaration snapshot and CLI declaration import restriction are not enforced.                                         |
| Generated contracts      | Both linters and Vite+ type checking ignore `packages/contracts/**`; Oxfmt remains the only staged quality step for the contracts package.                                                                       |
| Non-JavaScript formats   | Oxlint plugins cannot provide custom parsers or file languages. ESLint covers JSON, JSONC, YAML, and Markdown semantic rules, while Oxfmt remains responsible for their formatting.                              |
| Markdown code blocks     | ESLint validates the Markdown document, but fenced JavaScript and TypeScript blocks are not passed through the former overlapping preset. This remains deferred rather than duplicating the Oxlint rule set.     |
| Override-scoped settings | The three Dify UI Tailwind rules are disabled with the rest of ESLint's code path. Oxlint still applies the web `react-x.additionalStateHooks` setting globally because it cannot scope settings to an override. |

Suppression comments belong to exactly one linter. Use `oxlint-disable` for code rules from `packages/tooling/lint.config.ts`, and use `eslint-disable` only for non-code rules from `packages/tooling/eslint.ts`. Oxlint deliberately sets `respectEslintDisableDirectives` to `false`, so an ESLint comment cannot hide an Oxlint finding.

### Inline Disable Comments

Prefer fixing the finding. When an exception is necessary, name the specific rule and use `oxlint-disable-next-line` at the affected statement. For a shared exception spanning several statements, use a bounded disable/enable pair. File-wide disable comments are forbidden, including in tests. `dify/no-file-wide-disable` reports an error when a block disable has any rules left disabled at the end of the file; a matching enable must restore every disabled rule. The native `unicorn/no-abusive-eslint-disable` rule also rejects disables without rule names, which would otherwise suppress the custom check itself.

For existing violations that cannot be fixed in the current change, remove the file-wide comment and record a scoped bulk-suppression baseline instead of turning the rule off for the file:

```sh
vp run -w lint:oxlint path/to/file.spec.tsx --suppress-all
```

Review the `oxlint-suppressions.json` diff and retain only the intended file/rule counts. The rule remains active and findings beyond the recorded count are reported; this is a count baseline, not a list of specific suppressed lines. Avoid repository-wide `--suppress-all` for a scoped cleanup. After fixing violations, use `--prune-suppressions` as described above.

Use `packages/tooling/lint.config.ts` overrides only when a rule is intentionally inapplicable to a file, and `ignorePatterns` only when the entire file must be excluded, such as generated output. Explain the reason next to the configuration. Do not migrate existing violations to a blanket rule-off override or broaden exceptions to future files with a directory glob.

Explain the concrete reason after `--`: which external contract, lifecycle, or rule limitation makes the exception necessary. A description that merely repeats the rule or says "fix lint" is insufficient. New or modified disables must include this explanation; existing test typing exceptions can be addressed incrementally.

`dify/require-disable-directive-description` uses Oxlint's parsed directives to report missing explanations, including JSX comments. It runs at `error`; existing undescribed exceptions are tracked in the bulk-suppression baseline for incremental cleanup. Enable comments do not need a repeated explanation. This rule does not assess whether a reason is valid and does not replace review. Do not add generic descriptions just to silence it.

`reportUnusedDisableDirectives` runs at `error` repository-wide. Remove an exception when the finding no longer exists. Keep both checks active: a described disable may still be unused, and a used disable may still lack a reason.

Additional suppression guardrails enforced in `packages/tooling/lint/governance.ts` (wired via `packages/tooling/lint.config.ts`) and CI:

- **Inline disable allowlist (`dify/no-restricted-disable`)**: Only the explicitly allowlisted rules in `packages/tooling/lint/governance.ts` (25 base rules plus 2 test-only rules in test overrides) may be suppressed inline, with rule-specific remediation hints for commonly mis-disabled rules. The meta-governance rules (`dify/no-restricted-disable`, `dify/no-file-wide-disable`, `dify/require-disable-directive-description`, and `unicorn/no-abusive-eslint-disable`) are hardcoded as permanently un-disableable regardless of allowlist configuration.
- **Production `@ts-expect-error` ban (`typescript/ban-ts-comment`)**: `@ts-expect-error`, `@ts-ignore`, and `@ts-nocheck` are forbidden in production code. `@ts-expect-error` is permitted only with a description of at least 10 characters in test and type-contract files (`**/*.{spec,test,test-d}.*`, `**/__tests__/**`, `web/test/**`, `packages/**/test/**`, `cli/test/**`, and `sdks/nodejs-client/tests/**`).
- **PR-diff inline suppression audit**: `packages/tooling/scripts/audit-inline-suppressions.ts` runs in the `TS Common` workflow job on pull requests to surface any newly added `oxlint-disable*`, `eslint-disable*`, `@ts-expect-error`, `@ts-ignore`, or `@ts-nocheck` directives as GitHub Actions notices and a step summary table.

### Web Module Boundaries

Four `dify/*` rules keep Web modules vertical and barrel-free:

- `dify/no-cross-domain-parent-imports` (all Web TypeScript files) rewrites `../` imports
  that leave the current feature, service, or component domain to the `@/` alias.
- `dify/prefer-relative-child-imports` (all Web TypeScript files) rewrites `@/` imports of
  the current directory or its children to `./` paths.
- `dify/no-test-imports-in-prod` (Web production files) rejects imports of test utilities,
  mocks, and specs from production code.
- `dify/feature-boundary` (Web production files) checks static imports, re-exports, and
  literal `import()` calls:
  - Only root-level files of another feature are public: `@/features/<name>/<file>`, where
    `<file>` is a module or a folder with an `index` entrypoint. Deeper paths such as
    `@/features/agent-v2/roster/components/agent-form` are internal. Files inside the same
    feature and App Router files under `web/app/` outside `web/app/components/` are exempt;
    `features/logs/filters/` is an explicitly shared subpath.
  - Shared platform features (`system-features`, `account-profile`, `theme`,
    `app-access-error`, `knowledge-fs-availability`, `marketplace`, `dsl-import`,
    `file-scan`, `logs`, `log-export`, `tag-management`) must not import product features.
    Every other `web/features/*` folder is a product feature.
  - `web/app/components/base/**` may import shared platform features and other base
    components, but not product features or other `web/app/components/*` domains.

Existing `dify/feature-boundary` violations are baselined in `oxlint-suppressions.json`.
The rule cannot be disabled inline; update the platform feature list in
`packages/tooling/plugins/eslint/rules/feature-boundary.ts` when a feature changes tier.

### Handwritten HTTP Calls

Web uses native Oxlint rules to discourage deprecated APIs and new handwritten requests:

- `typescript/no-deprecated` rejects references to deprecated APIs across Web (including
  tests, mocks, and scripts); generated `consoleClient`, `consoleQuery`,
  `webAppClient`, `webAppQuery`, and marketplace clients remain allowed.
- `no-restricted-globals` and `no-restricted-properties` reject direct global
  `fetch` / `XMLHttpRequest` references, including `window`, `globalThis`, `global`,
  and `self` property access.
- `no-restricted-imports` rejects new value imports from common HTTP packages
  (including Ky, Axios, Undici and Node http/https). Type-only imports remain allowed.
  Existing legacy-service and localStorage import/access restrictions remain active.
  Retired wrapper modules (`@/service/datasets`, `@/service/tools`, `@/service/plugins`)
  are also restricted so they are not reintroduced; use `consoleQuery`, `consoleClient`,
  or `marketplaceQuery`.
- `no-restricted-properties` also rejects any `randomUUID` property access, such as
  `crypto.randomUUID()` or `globalThis.crypto?.randomUUID?.()`. Browsers expose it only
  in secure contexts, so it is undefined on self-hosted consoles opened over plain HTTP.
  Use `v4` from `uuid`, which calls the native API when available and falls back to
  `crypto.getRandomValues`. Server-only code may disable the rule inline with a reason.

Raw transport and HTTP-client import restrictions apply only to production code. Remaining
transport-internal counts in `oxlint-suppressions.json` should only be pruned, never raised;
for a justified new special transport, use a scoped `oxlint-disable-next-line` with a concrete
contract reason. Dynamic property access, indirect loading, and Query ownership still require
review.

### Translation Function Types

`dify/require-i18n-namespace` requires translation hook calls to use non-empty
inline namespace arrays, including single namespaces: `useTranslation(['common'])`.
Strings and indirect arguments are rejected; only calls reading the `i18n`
instance alone may omit namespaces. Both `react-i18next` and `#i18n` are checked.
The shared client/server adapter accepts typed non-empty tuples and forwards them
through one documented lint exception in its client implementation.

`dify/require-t-function-namespace` requires i18next `TFunction` types to declare a
non-empty inline tuple of namespace string literals. Use `TFunction<['common']>`
or `TFunction<['common', 'workflow']>`; readonly tuples are also supported.
Omitted arguments, single strings, broad namespace types, tuple aliases, and
unions or rest elements inside the tuple are rejected. Named import aliases,
namespace imports, and inline `import('i18next').TFunction` types are checked.

Declare the namespaces the helper or component actually uses. TypeScript checks
translation keys and compatibility with callers; the lint rule does not infer
transitive dependencies or detect unused namespaces. Keep the first namespace
compatible with the caller because it defines the default translation namespace.
The rule has no automatic fix because choosing the dependencies requires reading
the translation calls.

### Client Directive Rule

`dify/no-use-client` forbids the `use client` directive in `web/` and
`packages/nuqs-jotai/`, where no code runs through React Server Components. Its fix
removes the directive. `packages/dify-ui/` keeps the directive because the published
package can be consumed by applications that use Server Components.

### TanStack Query Governance Rules

- `dify/no-query-data-type-parameters` forbids explicit generic type arguments on
  `useQuery`, `useSuspenseQuery`, `useInfiniteQuery`, `useSuspenseInfiniteQuery`,
  `useMutation`, `getQueryData`, and `setQueryData`. Pass tagged keys from
  `consoleQuery`, `webAppQuery`, or `queryOptions()` so cache and hook data types are
  inferred from `DataTag` or `queryFn` / `mutationFn`. Batch prefix operations such as
  `setQueriesData` and `getQueriesData` are excluded because partial prefix keys do not
  carry a single `DataTag`.
- `dify/no-mutation-policy-bypass` forbids spreading `*.mutationOptions()` (or a
  `*MutationOptions()` helper that wraps it) into an object literal and overwriting
  `onMutate`, `onSuccess`, `onError`, or `onSettled`, as well as calling a policy callback
  manually. Pass caller callbacks directly to `mutationOptions({ onSuccess })` so
  `createPolicyQueryUtils` runs both the shared cache policy and caller side effects. It
  also reports a `mutationFn` that calls a `consoleClient` write (`.post`, `.put`,
  `.patch`, `.delete`) directly: such a mutation has no oRPC `mutationKey`, skips
  `web/service/console/policies/`, and is invisible to
  `web/service/console/mutation-invalidation.ts`. Use `consoleQuery.*.mutationOptions()`.
  A custom `mutationFn` is allowed where the generated key and policy still surround it:
  inside `consoleQuery.<path>.mutationOptions({ mutationFn })`, or beside a spread such as
  `{ ...consoleQuery.<path>.mutationOptions(), mutationFn }` that no later property or
  spread strips of its `mutationKey` or callbacks. Every write in that `mutationFn` must be
  the same procedure, `consoleClient.<path>`; a write to another procedure is reported.
  A mutation that genuinely orchestrates several writes may opt out with a documented
  inline disable directive; existing occurrences are baselined in `oxlint-suppressions.json`.
- `dify/no-manual-query-key-concat` forbids `queryKey` arrays that spread a generated
  `consoleQuery`, `webAppQuery`, or `marketplaceQuery` key (`.key()`, `.queryKey()`,
  `.infiniteKey()`) and append segments by hand. Pass `input` (and `context` for WebApp
  scopes) to `queryOptions()` / `infiniteOptions()` so the generated key, its `DataTag`,
  and prefix invalidation stay intact. It cannot be disabled inline.
- `dify/prefer-keep-previous-data-for-key` forbids bare `placeholderData: keepPreviousData`
  when the same options (or a spread `queryOptions()` / `infiniteOptions()` call) pass
  `input.params` with an entity ID (`id` or `*_id`). Use `keepPreviousDataForKey` from
  `@/service/query-placeholder` so rows from the previous entity are not shown after a
  switch. Workspace-wide lists without an entity path param are unaffected.
- `dify/prefer-invalidate-query-keys` applies across `web/` (excluding tests, mocks,
  `web/service/query-invalidation.ts`, and
  `web/service/console/mutation-invalidation.ts`). It forbids direct
  `.invalidateQueries(...)` calls and directs callers to `invalidateQueryKeys`, which
  cancels in-flight first loads and unmounted/unobserved queries before invalidating
  (unless `refetchType: 'none'` or `cancelRefetch: false` is passed). Supported filter
  and invalidation options (`exact`, `predicate`, `refetchType`, `cancelRefetch`,
  `throwOnError`) are passed through `invalidateQueryKeys`; rare unsupported filter
  options require a documented `oxlint-disable-next-line` directive.

### Introducing New Plugins or Rules

Prefer a native Oxlint rule. If none exists, verify that the rule works through an Oxlint JS plugin on representative files. Record unsupported code rules as migration gaps instead of adding them to ESLint; reserve the ESLint configuration for non-code languages that Oxlint cannot parse. Do not add the Antfu ESLint config as a dependency or enable rules already covered by Oxlint.
