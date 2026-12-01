# Testing and Development

Run `vp check packages/dify-ui` from the repository root for formatting, lint, and TypeScript
diagnostics. Run the remaining commands from `packages/dify-ui/`:

- `vp test --project unit` runs primitive unit tests.
- `vp test run --project unit --changed=origin/main` runs only unit tests affected by this branch
  and uncommitted changes. Pull request CI runs this selection without coverage; the merge queue
  runs the full project with coverage.
- `vp run storybook` starts Storybook.
- `vp test --project storybook --run` (or `vp run test:storybook`) runs Storybook component tests in browser mode (light theme).
- `vp test --project storybook-dark --run` (or `vp run test:storybook:dark`) runs Storybook component tests in browser mode (dark theme).
- `vp test` runs all test projects.

## Test boundary

This guide owns the Dify UI testing policy and runtime setup. Add tests for observable Dify
integration behavior or a reproducible regression, not merely because a component or prop exists.
Check existing stories and tests before adding coverage. Browser execution alone does not justify
a new case; review incidental visual adjustments in Storybook without adding a permanent test.

The package has three [Vitest projects]. All run in Playwright Chromium [Browser Mode]; the project
name identifies the behavior owner, not a different runtime.

Primitive unit-test Playwright traces are disabled locally to avoid large disk usage. CI retains
traces on failure under `.vitest-browser/traces/`. Storybook failure screenshots are isolated by
theme project (`storybook` or `storybook-dark`) and package-relative story path under
`.vitest/attachments/failure-screenshots/` across both `vp test` and standalone `--project
storybook*` / `test:storybook*` runs.

Use Storybook for a documented component example. Every story is a render contract and runs the
configured accessibility checks through the [Storybook Vitest addon]. Add `play` when the example
also owns visible state changes, user interaction, keyboard paths, overlay flows, form behavior,
loading behavior, or controlled-state coordination.

Use regular Vitest tests for Dify integration behavior that does not need a documented example,
such as submitted values, store behavior, or a known regression reached through a public API.
Prop passthrough alone does not justify a test. Assert the resulting behavior instead of CSS class
names or private structure, and do not duplicate behavior already owned by Base UI or the browser.
Vitest 5 browser locators match string names exactly by default. Assert a control's accessible name
or description when that is the contract. `toHaveTextContent` also checks the full text exactly;
use `toMatchTextContent` only when the complete text is intentionally outside the test's scope.

Storybook [accessibility testing] uses `a11y.test = 'error'`, so enabled violations fail the test.
Color contrast is the only globally disabled rule because it is a known design-token gap. Do not
add another global exception. Keep a temporary exception local to the affected story, and do not
use a `play` test in place of an accessibility fix.

## Type contracts

Keep compile-only public API fixtures in `__tests__/types.tsx`; package type checking includes them
without registering runtime tests. Import public subpaths, verify useful inference with
`expectTypeOf`, and use `@ts-expect-error` for intentional API boundaries. Cover nullable callbacks,
value models and unsupported composition, not every forwarded prop. Runtime assertions cannot
prove TypeScript inference, and type fixtures cannot prove focus, DOM semantics or interaction.

A documented example and its `play` belong in one story; do not create an automatic duplicate just
to run the same render. Keep Docs autoplay off for examples that move focus or open portals. Retain
explicit open previews when needed for accessibility checks on popup content. Regressions that do
not teach a distinct usage belong in the unit project rather than extra sidebar entries.

## Animation setup

Base UI can wait for `element.getAnimations()` before unmounting transition-driven components.
[`vitest.setup.ts`] sets `BASE_UI_ANIMATIONS_DISABLED = true` for primitive tests
that assert final DOM state. Storybook uses its preview setup and retains real animation lifecycles.
A unit test that intentionally asserts animation behavior may set the flag to `false` locally,
but must restore the previous value during cleanup.

[Browser Mode]: https://vitest.dev/guide/browser
[Storybook Vitest addon]: https://storybook.js.org/docs/writing-tests/integrations/vitest-addon/index
[Vitest projects]: https://vitest.dev/guide/projects.html
[`vitest.setup.ts`]: ../vitest.setup.ts
[accessibility testing]: https://storybook.js.org/docs/writing-tests/accessibility-testing
