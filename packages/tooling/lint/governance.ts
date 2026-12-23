import type { OxlintConfig } from 'vite-plus/lint'

type RuleEntry = NonNullable<OxlintConfig['rules']>[string]

/** Rules permitted in inline suppression comments across production and test code. */
export const allowedInlineDisableRules = [
  'better-tailwindcss/enforce-logical-properties',
  'dify/no-always-open-overlay',
  'dify/no-focus-ring',
  // An illustration of a page draws the same bars without anything loading.
  'dify/no-handwritten-skeleton',
  // Multi-step orchestrations (several writes behind one mutation) have no single generated procedure.
  'dify/no-mutation-policy-bypass',
  'dify/no-overlay-delay-override',
  'dify/no-query-data-type-parameters',
  'dify/no-raw-reactflow-graph-write',
  'dify/require-i18n-namespace',
  'eslint/no-alert',
  'jsx-a11y/click-events-have-key-events',
  'jsx-a11y/no-autofocus',
  'jsx-a11y/no-noninteractive-element-interactions',
  'jsx-a11y/no-static-element-interactions',
  'no-barrel-files/no-barrel-files',
  'no-console',
  'no-restricted-globals',
  'no-restricted-imports',
  'no-restricted-properties',
  'no-template-curly-in-string',
  'node/no-top-level-await',
  'react/incompatible-library',
  'react/no-array-index-key',
  'react/no-clone-element',
  'react/no-danger',
  'react/set-state-in-effect',
  'shadcn/no-restyle',
  'typescript/consistent-type-definitions',
  'typescript/no-deprecated',
  'typescript/only-throw-error',
]

/** Additional rules allowed for inline suppression inside test and type-contract files. */
export const testAllowedInlineDisableRules = [
  ...allowedInlineDisableRules,
  'typescript/prefer-promise-reject-errors',
  'unicorn/error-message',
]

/** Actionable remediation hints emitted when a disallowed inline suppression comment is flagged. */
export const restrictedDisableHints: Record<string, string> = {
  'dify/prefer-tailwind-icons':
    'Replace icon library components with Tailwind CSS icon classes (i-ri-* or i-custom-* from @dify/iconify-collections).',
  'react/button-has-type':
    'Add an explicit type attribute (`type="button"`, `type="submit"`, or `type="reset"`) to every `<button>`.',
  'react/capitalized-calls':
    'Render React components with JSX (`<Component />`) instead of calling them as functions.',
  'react/exhaustive-deps':
    'Fix the dependency array, derive values during render, or extract a non-reactive callback with useEffectEvent.',
  'react/exhaustive-effect-dependencies':
    'Align Effect dependencies with reactive values, remove redundant entries, or extract non-reactive callbacks with useEffectEvent.',
  'react/globals':
    'Do not reassign module-scope variables during render; use React state, context, or test-scoped setup.',
  'react/hooks': 'Call React hooks unconditionally at the top level using static hook identifiers.',
  'react/immutability':
    'Do not mutate props, state, hook return values, or render-captured values; copy before mutating (for example with `toSorted` or object spread) or move updates into state.',
  'react/jsx-no-constructed-context-values':
    'Memoize the Context value object or split changing values into separate contexts/atoms.',
  'react/memo-dependencies':
    'Align `useMemo`/`useCallback` dependencies with all captured reactive values or remove unnecessary manual memoization.',
  'react/no-object-type-as-default-prop':
    'Hoist default object/array/function prop values to module scope or compute them inside the component body.',
  'react/preserve-manual-memoization':
    'Align manual `useMemo`/`useCallback` dependencies with React Compiler inference or remove redundant manual memoization.',
  'react/refs':
    'Do not read or write `ref.current` during render; move ref access to event handlers, Effects, or callback refs, or derive rendered values from state.',
  'react/rules-of-hooks':
    'Call React hooks unconditionally at the top level of components or custom hooks.',
  'dify/no-cross-domain-parent-imports':
    'Import modules outside the current feature, service, or component domain through the `@/` alias; run `vp lint --fix` to rewrite them.',
  'dify/no-focus-outline-transition':
    'Set the focus outline color at rest (for example `outline-state-accent-solid`) so `transition-colors`/`transition` does not animate `outline-color` from `currentColor`, or narrow the transition properties.',
  'dify/feature-boundary':
    'Import another feature only through a root-level `@/features/<name>/<file>` entrypoint, keep shared platform features and `app/components/base` free of product features, and inject product behavior from the caller.',
  'dify/no-test-imports-in-prod':
    'Move logic shared by production and tests into a production module instead of importing test utilities, mocks, or specs.',
  'dify/prefer-relative-child-imports':
    'Import files in the current directory or its children with `./` paths; run `vp lint --fix` to rewrite them.',
  'dify/prefer-react-component':
    'Extract JSX-returning helper functions directly invoked inside components or hooks into standalone React components.',
  'eslint-react/no-context-provider':
    'Use <Context value={...}> for React 19 contexts or <ContextSelectorProvider> from @/context/selector-provider for use-context-selector contexts.',
  'eslint-react/use-state':
    'Destructure useState as [value, setValue] or name non-tuple controller hooks without the use*State suffix.',
  'jsx-a11y/no-redundant-roles':
    'This rule is already disabled at config level for web/ in packages/tooling/lint.config.ts.',
  'typescript/no-explicit-any':
    'Use unknown, generics, or a narrow domain type instead of suppressing any inline.',
  'typescript/no-floating-promises':
    'Await the promise, return it, or mark an intentional fire-and-forget call with void.',
  'typescript/no-misused-promises':
    'Wrap async event handlers or return void explicitly instead of suppressing inline.',
  'typescript/ban-ts-comment':
    'Production code forbids @ts-expect-error/@ts-ignore; fix the underlying type or add a runtime type guard.',
  'vitest/no-conditional-expect':
    'Split conditional assertions into dedicated test cases, assert preconditions unconditionally before narrowing, or use expect(...).rejects / toThrow instead of try/catch expect blocks.',
  'vitest/valid-expect':
    'Attach a synchronous rejection handler (for example, void promise.catch(() => {})) before advancing timers or triggering cleanup, then directly await expect(promise).rejects.',
}

/** TypeScript suppression comment policy enforced across production files. */
export const productionBanTsCommentRule = [
  'error',
  {
    'ts-expect-error': true,
    'ts-ignore': true,
    'ts-nocheck': true,
    'ts-check': false,
  },
] satisfies RuleEntry

/** TypeScript suppression comment policy permitting documented `@ts-expect-error` assertions in test files. */
export const testBanTsCommentRule = [
  'error',
  {
    'ts-expect-error': 'allow-with-description',
    'ts-ignore': true,
    'ts-nocheck': true,
    'ts-check': false,
    minimumDescriptionLength: 10,
  },
] satisfies RuleEntry

/** File globs matched by test-only inline suppression and `@ts-expect-error` type-contract overrides. */
export const testAndTypeContractFiles = [
  '**/*.{spec,test,test-d}.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  '**/__tests__/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  'web/test/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  'packages/**/test/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  'packages/dify-ui/test-utils/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  'cli/test/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  'sdks/nodejs-client/tests/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
]
