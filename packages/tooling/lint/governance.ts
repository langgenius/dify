import type { OxlintConfig } from 'vite-plus/lint'

type RuleEntry = NonNullable<OxlintConfig['rules']>[string]

/** Rules permitted in inline suppression comments across production and test code. */
export const allowedInlineDisableRules = [
  'better-tailwindcss/enforce-logical-properties',
  'dify/no-always-open-overlay',
  'dify/no-focus-ring',
  'dify/no-query-data-type-parameters',
  'dify/no-raw-reactflow-graph-write',
  'dify/require-i18n-namespace',
  'dify/require-title-for-truncated-text',
  'react/set-state-in-effect',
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
  'react/no-array-index-key',
  'react/no-clone-element',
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
  'react/exhaustive-deps':
    'Fix the dependency array, derive values during render, or extract a non-reactive callback with useEffectEvent.',
  'react/rules-of-hooks':
    'Call React hooks unconditionally at the top level of components or custom hooks.',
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
