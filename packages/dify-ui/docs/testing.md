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
- `vp run test:visual` runs visual regression tests (`*.visual.spec.{ts,tsx}`).
- `vp run test:visual:update` updates visual regression baseline screenshots.
- `vp test` runs all test projects.

## Test boundary

This guide owns the Dify UI testing policy and runtime setup. Add tests for observable Dify
integration behavior or a reproducible regression, not merely because a component or prop exists.
Check existing stories and tests before adding coverage. Browser execution alone does not justify
a new case; review incidental visual adjustments in Storybook without adding a permanent test.

The package has four [Vitest projects]. All run in Playwright Chromium [Browser Mode]; the project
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
names (`toHaveClass` is forbidden by lint in package tests) or private structure, and do not
duplicate behavior already owned by Base UI or the browser.
Vitest 5 browser locators match string names exactly by default. Assert a control's accessible name
or description when that is the contract. `toHaveTextContent` also checks the full text exactly;
use `toMatchTextContent` only when the complete text is intentionally outside the test's scope.

Storybook [accessibility testing] uses `a11y.test = 'error'`, so enabled violations fail both light
and dark runs, including `color-contrast`. Do not add global rule exceptions in
`.storybook/preview.tsx`. When a known design-token gap cannot be fixed without diverging from the
package tokens, keep the exception local to the affected story and scope the `color-contrast`
`selector` to the affected theme (`html[data-theme="light"]` or `html[data-theme="dark"]`) and
offending elements (for example, `*:not(html[data-theme="dark"] ...)`), rather than setting
`enabled: false`. Do not use a `play` test in place of an accessibility fix.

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

## Visual regression

Use `src/**/__tests__/**/*.visual.spec.{ts,tsx}` (typically `src/<component>/__tests__/index.visual.spec.tsx`)
for primitives whose visual appearance, light/dark token parity, focus indicators, or overlay layout
warrant pixel-level regression coverage without duplicating unit behavior assertions or Storybook
`play` tests.

- **Declarative helper**: Author matrices with `describeVisual` or `expectVisualThemes` from
  [`src/internal/visual-test.tsx`]. Each scenario renders synchronously into both `light` and
  `dark` themes inside a deterministic `bg-components-panel-bg text-text-primary` surface canvas,
  waits for `document.fonts.ready` and two animation frames, defaults baseline names to Vitest's
  fully qualified test name (`expect.getState().currentTestName`) unless `name` is set explicitly,
  and asserts `toMatchScreenshot` (`pixelmatch`, `threshold: 0.1`,
  `allowedMismatchedPixelRatio: 0.002`, `allowedMismatchedPixels: 120` — Vitest enforces the
  stricter limit so small icons and focus rings cannot slip past full-page captures).
- **Deterministic runtime**: [`vitest.visual.setup.ts`] and [`vitest.visual.css`] lock the viewport
  to `1280x720`, bundle `@fontsource-variable/inter` (`Inter Variable`), disable CSS animations,
  transitions, and caret blink, and disable Base UI animations.
- **Linux Chromium single source of truth**: Reference PNGs live beside each spec directory under
  `src/**/__tests__/**/__screenshots__/` (with non-`index` spec files nested under
  `__screenshots__/<spec-name>/`) without OS or browser suffixes (`-darwin`/`-linux`) because CI
  (`depot-ubuntu-24.04-4` Linux Chromium) is the sole source of truth for font rasterization and
  subpixel anti-aliasing. Do not commit macOS-generated baselines.
- **Generating or updating baselines**: Dispatch the [visual baseline update workflow] with
  `pr_number` (or `branch`). A read-only job runs `pnpm -C packages/dify-ui test:visual:update` on
  `depot-ubuntu-24.04-4`, then a separate trusted job validates and commits only updated
  `__screenshots__/**/*.png` files back to the PR branch. When repository visual-baseline GitHub
  App credentials (`DIFY_UI_VISUAL_BASELINES_APP_CLIENT_ID` and
  `DIFY_UI_VISUAL_BASELINES_APP_PRIVATE_KEY`) are configured, the push triggers PR checks
  automatically; otherwise it falls back to `GITHUB_TOKEN`, so push a follow-up commit (or close
  and reopen the PR) to trigger required CI checks on the updated PR head.

[Browser Mode]: https://vitest.dev/guide/browser
[Storybook Vitest addon]: https://storybook.js.org/docs/writing-tests/integrations/vitest-addon/index
[Vitest projects]: https://vitest.dev/guide/projects.html
[`src/internal/visual-test.tsx`]: ../src/internal/visual-test.tsx
[`vitest.setup.ts`]: ../vitest.setup.ts
[`vitest.visual.css`]: ../vitest.visual.css
[`vitest.visual.setup.ts`]: ../vitest.visual.setup.ts
[accessibility testing]: https://storybook.js.org/docs/writing-tests/accessibility-testing
[visual baseline update workflow]: ../../../.github/workflows/dify-ui-visual-baselines.yml
