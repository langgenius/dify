# Component Effects, Navigation, And Runtime Cost

Read this document when a change introduces Effects, navigation side effects, memoization, preloading, or render-cost optimizations.

## Effects And React Compiler Purity

- Keep render pure and React Compiler-safe: do not read or write `ref.current` during render (`react/refs`), do not mutate props, state, hook return values, or render-captured objects/arrays (`react/immutability`), and do not reassign module-scope variables during render (`react/globals`).
- Call hooks unconditionally at the top level with static identifiers (`react/hooks`) and render components with JSX instead of calling them as functions (`react/capitalized-calls`).
- Extract JSX-returning inner helper functions (`renderHeader()`, `renderBody()`) into standalone React components (`dify/prefer-react-component`) so props are explicit and React Compiler can optimize them independently.
- Avoid inline object/array/function literals as default prop values (`react/no-object-type-as-default-prop`) and avoid constructing fresh Context `value` objects on every render (`react/jsx-no-constructed-context-values`).
- Keep manual `useMemo`/`useCallback` dependencies aligned with captured reactive values (`react/preserve-manual-memoization`, `react/memo-dependencies`) or drop redundant manual memoization.
- Use Effects only to synchronize with a named external system such as a browser API, subscription, timer, analytics integration, non-React widget, or imperative DOM API, with exact reactive dependencies (`react/exhaustive-effect-dependencies`).
- Do not use Effects to transform render state, handle user actions, copy query data, reset state from props, or fetch data owned by framework APIs or TanStack Query.
- Initialize query-backed form sessions after their defaults are available instead of copying data through Effects. Use a stable semantic identity key when the represented identity changes; use the intended surface lifecycle for per-session reset.

## Navigation

- Use `Link` for ordinary navigation.
- Use router APIs for command-flow side effects such as mutation success, guarded redirects, or form submission.
- Keep shareable navigation state in the URL rather than hidden component state.

## Runtime Cost

- Move changing state to the smallest consumer before considering memoization. Stable parent content can be lifted and passed as children.
- Avoid `memo`, `useMemo`, and `useCallback` unless identity or computation has a demonstrated consumer or measurable cost.
- Start independent remote work together and await it near the branch that consumes it. Avoid introducing request waterfalls.
- Load heavy optional surfaces on demand when they sit behind a dialog, tab, command, or feature activation.
- Use narrow selectors or field-level atoms for broad stores and subscriptions. Do not optimize simple primitive expressions merely for stylistic consistency.
