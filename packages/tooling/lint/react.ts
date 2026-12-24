import type { OxlintConfig } from 'vite-plus/lint'
import tanstackQuery from '@tanstack/eslint-plugin-query'
import { stylingContractRules } from './styling-contracts.ts'

type OxlintRules = NonNullable<OxlintConfig['rules']>
type OxlintOverride = NonNullable<OxlintConfig['overrides']>[number]

const tanstackQueryRules = {
  ...tanstackQuery.configs['flat/recommended'][0]!.rules,
  '@tanstack/query/no-rest-destructuring': 'error',
  '@tanstack/query/prefer-query-options': 'error',
} satisfies OxlintRules

/**
 * React Compiler rules enabled across the workspace.
 * Remaining compiler correctness rules (`error-boundaries`, `exhaustive-deps`, `purity`,
 * `set-state-in-effect`, `set-state-in-render`, `static-components`, `use-memo`) are active via
 * top-level `categories.correctness`. `react/todo` (compiler bailout diagnostics for valid JS such
 * as `try/finally`) and `react/rule-suppression` stay off intentionally.
 */
export const reactCompilerRules = {
  'react/capitalized-calls': 'error',
  'react/exhaustive-effect-dependencies': 'error',
  'react/globals': 'error',
  'react/hooks': 'error',
  'react/immutability': 'error',
  'react/incompatible-library': 'error',
  'react/invariant': 'error',
  'react/memo-dependencies': 'error',
  'react/no-deriving-state-in-effects': 'error',
  'react/preserve-manual-memoization': 'error',
  'react/refs': 'error',
  'react/rule-suppression': 'off',
  'react/syntax': 'error',
  'react/todo': 'off',
  'react/void-use-memo': 'error',
} satisfies OxlintRules

/** React, TanStack Query, styling-contract, and UI-governance overrides for `web/` and Dify UI with its documentation site. */
export const webReactOverrides = [
  {
    // Dify UI is published, so it keeps the directive for consumers that use Server Components.
    files: [
      'web/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      'packages/nuqs-jotai/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    ],
    rules: {
      'dify/no-use-client': 'error',
    },
  },
  {
    files: [
      'web/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      'packages/dify-ui/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      'packages/dify-ui-docs/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    ],
    rules: {
      'react/button-has-type': 'error',
      'react/checked-requires-onchange-or-readonly': 'error',
      'react/iframe-missing-sandbox': 'error',
      'react/jsx-no-comment-textnodes': 'error',
      'react/jsx-no-constructed-context-values': 'error',
      'react/jsx-no-script-url': 'error',
      'react/jsx-no-target-blank': 'error',
      'react/jsx-no-useless-fragment': ['error', { allowExpressions: true }],
      'react/no-array-index-key': 'error',
      'react/no-children-prop': 'error',
      'react/no-clone-element': 'error',
      'react/no-danger': 'error',
      'react/no-namespace': 'error',
      'react/no-object-type-as-default-prop': 'error',
      'react/no-react-children': 'error',
      'react/no-redundant-should-component-update': 'error',
      'react/no-unknown-property': 'error',
      'react/no-unstable-nested-components': ['error', { allowAsProps: true }],
      'react/require-render-return': 'error',
      'react/rules-of-hooks': 'error',
      'react/style-prop-object': 'error',
      'react/unsupported-syntax': 'error',
      'eslint-react/no-class-component': 'error',
      'eslint-react/no-component-will-mount': 'error',
      'eslint-react/no-component-will-receive-props': 'error',
      'eslint-react/no-component-will-update': 'error',
      'eslint-react/no-context-provider': 'error',
      'eslint-react/no-create-ref': 'error',
      'eslint-react/no-duplicate-key': 'error',
      'eslint-react/no-forward-ref': 'error',
      'eslint-react/no-nested-lazy-component-declarations': 'error',
      'eslint-react/no-unnecessary-use-prefix': 'error',
      'eslint-react/no-unused-class-component-members': 'error',
      'eslint-react/no-unused-state': 'error',
      'eslint-react/no-use-context': 'error',
      'eslint-react/use-state': 'error',
      'eslint-react/jsx-no-children-prop-with-children': 'error',
      'eslint-react/jsx-no-key-after-spread': 'error',
      'eslint-react/jsx-no-leaked-dollar': 'error',
      'eslint-react/jsx-no-leaked-semicolon': 'error',
      'eslint-react/rsc-function-definition': 'error',
      'eslint-react/dom-no-flush-sync': 'error',
      'eslint-react/dom-no-hydrate': 'error',
      'eslint-react/dom-no-render': 'error',
      'eslint-react/dom-no-use-form-state': 'error',
      'eslint-react/web-api-no-leaked-event-listener': 'error',
      'eslint-react/web-api-no-leaked-fetch': 'error',
      'eslint-react/web-api-no-leaked-intersection-observer': 'error',
      'eslint-react/web-api-no-leaked-interval': 'error',
      'eslint-react/web-api-no-leaked-resize-observer': 'error',
      'eslint-react/web-api-no-leaked-timeout': 'error',
      'eslint-react/naming-convention-context-name': 'error',
      'eslint-react/naming-convention-id-name': 'error',
      'eslint-react/naming-convention-ref-name': 'warn',
      'eslint-react/no-access-state-in-setstate': 'error',
    },
  },
  {
    // The embedded marketplace page uses `postMessage` and checks `event.origin === marketplaceOrigin`.
    // Adding `sandbox` without `allow-same-origin` produces a `"null"` origin and breaks messaging,
    // while combining `allow-scripts` and `allow-same-origin` is itself flagged by this rule.
    files: ['web/app/components/plugins/marketplace/detail-dialog/frame.tsx'],
    rules: {
      'react/iframe-missing-sandbox': 'off',
    },
  },
  {
    files: ['web/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}'],
    rules: {
      'no-barrel-files/no-barrel-files': 'error',
      ...tanstackQueryRules,
      'dify/no-query-data-type-parameters': 'error',
      'unicorn/import-style': [
        'error',
        {
          extendDefaultStyles: false,
          styles: {
            react: { named: true },
            'react-dom': { named: true },
            'react-dom/client': { named: true },
            'react-dom/server': { named: true },
          },
        },
      ],
      'react/only-export-components': [
        'error',
        {
          allowConstantExport: true,
          allowExportNames: ['generateMetadata', 'viewport'],
        },
      ],
    },
  },
  {
    files: ['web/**/*.{jsx,tsx}', 'packages/dify-ui-docs/**/*.{jsx,tsx}'],
    rules: stylingContractRules,
  },
  {
    files: ['web/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}'],
    rules: {
      'dify/prefer-tailwind-icons': [
        'error',
        {
          prefix: 'i-',
          propMappings: {
            size: 'size',
            width: 'w',
            height: 'h',
          },
          libraries: [
            {
              source: '^@remixicon/react$',
              name: '^(?<set>Ri)(?<name>.+)$',
            },
          ],
        },
      ],
    },
  },
  {
    files: [
      'web/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      'packages/dify-ui/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      'packages/dify-ui-docs/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    ],
    excludeFiles: [
      '**/__tests__/**',
      '**/*.spec.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      '**/*.test.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    ],
    rules: {
      'dify/no-focus-outline-transition': 'error',
      'dify/no-focus-ring': 'error',
      'dify/prefer-react-component': 'error',
    },
  },
  {
    files: ['web/**/*.{jsx,tsx}'],
    excludeFiles: ['web/**/__tests__/**', 'web/**/*.spec.{jsx,tsx}', 'web/**/*.test.{jsx,tsx}'],
    rules: {
      'dify/no-always-open-overlay': 'error',
      'dify/no-button-triggered-combobox': 'error',
      'dify/no-overlay-delay-override': 'error',
      'dify/no-redundant-cursor-pointer': 'error',
    },
  },
  {
    files: [
      'web/**/__tests__/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      'web/**/*.spec.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      'web/**/*.test.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      'web/vitest.setup.ts',
      'web/test/i18n-mock.ts',
    ],
    rules: {
      'eslint-react/no-unnecessary-use-prefix': 'off',
    },
  },
] satisfies OxlintOverride[]

/** Component and hook style rules for Dify UI and its documentation site. */
export const difyUiComponentReactOverride = {
  files: [
    'packages/dify-ui/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'packages/dify-ui-docs/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  ],
  rules: {
    'func-names': ['error', 'as-needed'],
    'id-denylist': ['error', 'e'],
    'unicorn/import-style': [
      'error',
      {
        extendDefaultStyles: false,
        styles: {
          react: { namespace: true },
          'react-dom': { namespace: true },
          'react-dom/client': { namespace: true },
          'react-dom/server': { namespace: true },
        },
      },
    ],
    'react/function-component-definition': [
      'error',
      {
        namedComponents: ['function-declaration', 'function-expression'],
        unnamedComponents: ['arrow-function', 'function-expression'],
      },
    ],
    'react/jsx-fragments': ['error', 'element'],
    'react/jsx-no-useless-fragment': ['error', { allowExpressions: true }],
    'react/exhaustive-deps': [
      'error',
      {
        additionalHooks: 'useIsoLayoutEffect',
      },
    ],
  },
} satisfies OxlintOverride
