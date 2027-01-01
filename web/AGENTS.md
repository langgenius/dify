## Frontend Workflow

- Web is a pure Vite + React Router v8 SPA served in production by a lightweight Hono server (`web/server/`). With a local backend, start the API separately and use `./dev/start-web` or `pnpm -C web dev` for the frontend only; the Dev Container `start-web` alias also starts only the frontend. For a remote backend, use root `pnpm dev` to start the Vite dev server and the API proxy. The local API and proxy both default to port 5001, so do not start both on that port.
- React Compiler (`react({ compiler: true })` in `web/vite.config.ts`) automatically memoizes components, values, and functions at build time. Rely on the compiler instead of writing manual `useMemo`, `useCallback`, or `React.memo`—use them only as an escape hatch when precise control is needed (for example, Effect dependencies)—and follow the Rules of React so the compiler can safely optimize your code.
- Read `docs/test.md` only for frontend test work and `docs/lint.md` only when running or changing static checks.
- Use the repo-local `how-to-write-component` skill when implementation requires component ownership, state, data-flow, effect, or interaction-boundary decisions. Do not load it for test-only, copy-only, or styling-only changes.
- Use the repo-local `frontend-data-fetching` skill when writing, migrating, or reviewing API calls, TanStack Query hooks, cache policies, invalidation, prefetching, or SSE streaming.

## Package Contracts

Web owns application-specific requirements and consumes shared architecture guidance from skills and primitive contracts from Dify UI. Link to those owners instead of redefining their rules here.

- Before adding or keeping a toast, follow [Toasts]. A toast is only for a result the user cannot see where they acted.
- Before adding a skeleton, spinner or other loading state, follow [Loading]. Content must not move when it finishes loading.
- When adding or changing page layouts, navigation, or landmark elements, follow [Page landmarks] and inspect the composed page, including parent layouts.
- User-facing strings must use `web/i18n/locales/en-US/` keys. When adding or renaming a key, update every supported locale with the correct localized value.
- For new backend calls and migrated surfaces, use the owning generated client (`consoleQuery` / `consoleClient` from `@/service/console`, `webAppQuery` / `webAppClient` from `@/service/webapp`, or `marketplaceQuery` / `marketplaceClient` from `@/service/marketplace`); follow the `frontend-data-fetching` skill. Do not add handwritten REST helpers or DTO mirrors, mock-backed app state, or direct edits to generated contracts.
- Follow [Console cache policies] for cache effects shared by all callers. Successful console mutations refresh their own domain in the background by default. See [Cache updates after writes] for awaited refreshes, response writes, cross-domain invalidation (`alsoInvalidate`) and opt-outs (`invalidate: false`). Invalidate directly at a call site only for a user-driven refresh or retry, a refresh after a failed request, or a stream or task event.
- Prefer `@langgenius/dify-ui/*` primitives, data attributes, and design tokens. Use the [Dify UI package index] to find a primitive; read the relevant contract directly when it is already known. Preserve a visible focus indicator on the final focusable element.
- Reuse the Web `SearchInput` composite when its search, clear, and IME contract matches the feature; otherwise follow the canonical [Input Group contract].
- Give save and submit flows a real form boundary with visible labels and accessible errors. Use Dify UI `Form` when its structured submission and validation contract is the owner; otherwise use a native form. Follow the canonical [form contract].
- Follow the canonical [Button contract] and [IconButton contract] for action semantics, loading, accessible names, and primitive composition. Do not add a Web wrapper that hides those contracts.
- Follow [Keyboard commands] for hotkey ownership, targets, event consumption, typed bindings, and keycap display. Keep widget and editor keyboard semantics in their local owners.
- Follow [Accessible names] when choosing or changing visible labels, ARIA naming, descriptions, or visually hidden text. Web owns localization and feature-specific status announcements; do not redefine the Dify UI naming contract locally.
- Before switching UI by viewport width, read [Responsive layout]: one component tree, CSS for appearance, width in JavaScript only for behaviour.
- Follow the [Dify UI overlay contract] for primitive selection, portals, focus, and layering. Use `@langgenius/dify-ui/infotip` for an info glyph that opens explanatory content. Do not introduce a generic Web wrapper that recreates Dify UI overlay behavior.
- Before building a control that picks values from a list, such as a filter, a member or tag picker, or any popup with a search input above a list, follow [Selection] to choose between `Select`, `Combobox`, `Autocomplete` and a filterable `Menu`.
- For component-scoped timers, use [useTimeout] (`@langgenius/dify-ui/use-timeout`) instead of manual `setTimeout` refs and cleanup effects.
- For custom SVG icons, follow `../packages/iconify-collections/README.md`; do not add generated React icons under `app/components/base/icons/src/`.
- `docs/test.md` is the single source of truth for Web automated-test policy. Skills may route and execute that policy but must not redefine it.

[Accessible names]: ../packages/dify-ui-docs/content/guides/accessible-names/index.mdx
[Button contract]: ../packages/dify-ui-docs/content/components/button/index.mdx
[Cache updates after writes]: service/console/README.md#cache-updates-after-writes
[Console cache policies]: service/console/README.md#policy-ownership
[Dify UI overlay contract]: ../packages/dify-ui-docs/content/guides/overlays/index.mdx
[Dify UI package index]: ../packages/dify-ui/README.md
[IconButton contract]: ../packages/dify-ui-docs/content/components/icon-button/index.mdx
[Input Group contract]: ../packages/dify-ui-docs/content/components/input-group/index.mdx
[Keyboard commands]: docs/hotkeys.md
[Loading]: docs/loading.md
[Page landmarks]: docs/landmarks.md
[Responsive layout]: docs/responsive-layout.md
[Selection]: ../packages/dify-ui-docs/content/guides/selection/index.mdx
[Toasts]: docs/toasts.md
[form contract]: ../packages/dify-ui-docs/content/guides/forms/index.mdx
[useTimeout]: ../packages/dify-ui-docs/content/utilities/use-timeout/index.mdx
