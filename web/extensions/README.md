# Web Extensions

This directory owns the build-time extension host for `web/`. Extensions live as standalone
workspace packages under `packages/extensions/*` (`@dify-ext/*`) and are composed at build time
through `DIFY_EXTENSIONS`, without hardcoding product editions into core code.

## How Build-Time Composition Works

`web/extensions/catalog.ts` registers available extension packages and resolves
`process.env.DIFY_EXTENSIONS`:

| `DIFY_EXTENSIONS` value                                       | Behavior                                                                             |
| ------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| Unset or `all`                                                | Enables all registered extensions (default during in-repo transition)                |
| `none` or empty string                                        | Pure core build — zero extension JS chunks, routes, policies, or locale JSON emitted |
| Comma-separated IDs (e.g. `file-scan`, `education,file-scan`) | Enables only the listed subset                                                       |

At build time, `web/plugins/vite/extensions.ts` generates two virtual modules:

- `virtual:dify-extensions`: UI, route, and slot registrations plus statically unrolled composite
  hooks (compatible with React Rules of Hooks and React Compiler).
- `virtual:dify-extension-policies`: UI-free console query policies loaded by
  `web/service/console/query-policies.ts` without pulling extension UI into the `consoleQuery`
  initialization graph.

Build-time composition is orthogonal to runtime feature/permission gating: extensions still honor
backend `systemFeatures`, workspace `features`, and RBAC checks at runtime.

## Registered Extensions

| Extension ID         | Package                                                                   | Extension Points Used                                                                                                                                                                                                                                            | Locale Namespace                                           | Typical Usage | Notes                                                                                            |
| -------------------- | ------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------- | ------------- | ------------------------------------------------------------------------------------------------ |
| `education`          | `@dify-ext/education` (`packages/extensions/education`)                   | `routes.standalone` (`/education/apply`, `/education/verify`), `slots['apps.list.overlay']` (`EducationExpireNotice`)                                                                                                                                            | `education` (`locales/*/education.json`)                   | SaaS          | Still consumes temporary billing helpers via `@dify/web-sdk/billing` until billing is extracted. |
| `file-scan`          | `@dify-ext/file-scan` (`packages/extensions/file-scan`)                   | `integrationSections` (`file-scan`), `datasetSettingsSections` (`file-scan`), `policiesFile` (`fileScanPolicies`)                                                                                                                                                | `fileScan` (`locales/*/file-scan.json`)                    | SaaS, EE      | Consumed by `@dify-ext/new-rag` as a workspace dependency.                                       |
| `new-rag`            | `@dify-ext/new-rag` (`packages/extensions/new-rag`)                       | `routes.console.datasets` (`/datasets/new/*`), `slots` (`datasets.list.root`, `datasets.card.menu-top`, `chat.citation.knowledge-fs-action`, `mcp.authorize.knowledge-consent`), `policiesFile` (`knowledgeFsPolicies`), `queryGroupsFile` (`newRagQueryGroups`) | 12 `knowledge-*` namespaces (`locales/*/knowledge-*.json`) | SaaS, EE      | KnowledgeFS space management, documents, sources, retrieval, quality, tidy, and upgrade flows.   |
| `collaboration-demo` | `@dify-ext/collaboration-demo` (`packages/extensions/collaboration-demo`) | `routes.console` (`/collaboration-demo`)                                                                                                                                                                                                                         | `collaborationDemo` (`locales/*/collaboration-demo.json`)  | SaaS / Demo   | Interactive workflow collaboration walkthrough route.                                            |
| `custom-branding`    | `@dify-ext/custom-branding` (`packages/extensions/custom-branding`)       | `slots['settings.custom-branding']`                                                                                                                                                                                                                              | `custom` (`locales/*/custom.json`)                         | SaaS, EE      | Workspace custom logo and webapp branding settings tab.                                          |
| `cloud-ops`          | `@dify-ext/cloud-ops` (`packages/extensions/cloud-ops`)                   | `slots['console.layout.mounts']`, `slots['console.global.mounts']`, `slots['console.external-service-sync']`, `openSupportChat`                                                                                                                                  | —                                                          | SaaS          | Zendesk support widget/sync and in-site message notifications.                                   |
| `network-access`     | `@dify-ext/network-access` (`packages/extensions/network-access`)         | `slots['settings.ip-policies']`, `slots['access-point.network-access']`                                                                                                                                                                                          | —                                                          | SaaS, EE      | Workspace IP allowlist policies and app/agent access-control bindings.                           |
| `log-export`         | `@dify-ext/log-export` (`packages/extensions/log-export`)                 | `routes.standalone` (`/log-exports/*`), `slots['console.global.mounts']`, `slots['logs.conversation.export']`, `slots['logs.workflow.export']`, `slots['logs.agent.export']`                                                                                     | —                                                          | SaaS, EE      | Async conversation, workflow, and agent log export dialogs, notifications, and download route.   |

## Host SDK & Boundary Rules

Oxlint (`packages/tooling/lint.config.ts`) enforces a strict unidirectional boundary:

- **Core (`web/**`)** must not import `@dify-ext/*` directly (except `web/extensions/**`,
  `web/plugins/vite/**`, tests, and the temporary `web/features/new-rag/**` exemption).
- **Extensions (`packages/extensions/**`)** must not import `@/*` core internals directly; consume
  host capabilities only through `@dify/web-sdk/*` (`web/sdk/`), `@dify/contracts/*`, and
  `@langgenius/dify-ui/*`.

Current Host SDK entrypoints under `web/sdk/`:

| Entrypoint                    | Purpose                                                                                                                   |
| ----------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| `@dify/web-sdk/console`       | `consoleClient`, `consoleQuery`, `logoutMutationOptions`, error helpers                                                   |
| `@dify/web-sdk/query`         | UI-free `invalidateQueryKeys` (safe for extension `policies.ts`)                                                          |
| `@dify/web-sdk/state`         | `systemFeaturesQueryOptions`, `userProfileQueryOptions`, `currentWorkspaceAtom`, `useCredentialPermissions`, `useDocLink` |
| `@dify/web-sdk/notifications` | `toast`                                                                                                                   |
| `@dify/web-sdk/ui`            | Reusable UI composites (`DifyLogo`, `LoadingPlaceholder`, `SecretInput`, `TextLink`, `InfiniteScrollSentinel`)            |
| `@dify/web-sdk/shell`         | Shell/layout primitives (`ConsoleRuntimeProviders`, `RouteOutlet`, `PlanBadge`, `WorkplaceSelectorContent`)               |
| `@dify/web-sdk/hooks`         | Shared hooks (`useAsyncWindowOpen`, `useDocumentTitle`, `useFormatTimeFromNow`, `useTimestamp`)                           |
| `@dify/web-sdk/utils`         | Utilities (`basePath`, `buildIntegrationPath`, `getAvatarInitial`, storage helpers)                                       |
| `@dify/web-sdk/billing`       | Temporary bridge for billing helpers/atoms used by `education`                                                            |
| `@dify/web-sdk/extensions`    | Type definitions (`DifyWebExtension`, slot/section contracts)                                                             |

## Bundle Size Tracking

`.github/workflows/web-bundle-size.yml` measures the default merge build alongside
`DIFY_EXTENSIONS=none` and `DIFY_EXTENSIONS=file-scan`, and reports JS, CSS, and i18n gzip deltas
vs Base in PR comments and Actions summaries.
