import type { OxlintConfig } from 'vite-plus/lint'
import path from 'node:path'
import tanstackQuery from '@tanstack/eslint-plugin-query'
import storybook from 'eslint-plugin-storybook'
import { repositoryRoot } from '../paths.ts'
import { promotePresetWarnings } from './base.ts'
import { storyStylingContractRules, stylingContractRules } from './styling-contracts.ts'

type OxlintRules = NonNullable<OxlintConfig['rules']>
type OxlintOverride = NonNullable<OxlintConfig['overrides']>[number]

const difyUiPackageJson = path.resolve(repositoryRoot, 'packages/dify-ui/package.json')

const storybookStoryRules = promotePresetWarnings(
  Object.fromEntries(
    storybook.configs['flat/recommended']
      .filter((config) => config.name !== 'storybook:recommended:main-rules')
      .flatMap((config) => Object.entries(config.rules ?? {}))
      .filter(([name]) => name.startsWith('storybook/')),
  ),
) satisfies OxlintRules

const tanstackQueryRules = {
  ...tanstackQuery.configs['flat/recommended'][0]!.rules,
  '@tanstack/query/no-rest-destructuring': 'error',
  '@tanstack/query/prefer-query-options': 'error',
} satisfies OxlintRules

/** React Compiler rules not adopted yet; remaining compiler correctness rules run natively. */
export const disabledReactCompilerRules = {
  // React Compiler rules are not adopted yet.
  'react/globals': 'off',
  'react/immutability': 'off',
  'react/incompatible-library': 'off',
  'react/preserve-manual-memoization': 'off',
  'react/refs': 'off',
  'react/void-use-memo': 'off',
} satisfies OxlintRules

/** React, TanStack Query, styling-contract, and UI-governance overrides for `web/` and shared `packages/dify-ui/`. */
export const webReactOverrides = [
  {
    files: [
      'web/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      'packages/dify-ui/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    ],
    rules: {
      'react/iframe-missing-sandbox': 'error',
      'react/jsx-no-comment-textnodes': 'error',
      'react/jsx-no-script-url': 'error',
      'react/no-array-index-key': 'warn',
      'react/no-children-prop': 'warn',
      'react/no-clone-element': 'warn',
      'react/no-danger': 'warn',
      'react/no-namespace': 'error',
      'react/no-react-children': 'error',
      'react/no-unstable-nested-components': ['error', { allowAsProps: true }],
      'react/rules-of-hooks': 'error',
      'react/unsupported-syntax': 'error',
      'eslint-react/no-component-will-mount': 'error',
      'eslint-react/no-component-will-receive-props': 'error',
      'eslint-react/no-component-will-update': 'error',
      'eslint-react/no-context-provider': 'warn',
      'eslint-react/no-create-ref': 'error',
      'eslint-react/no-forward-ref': 'error',
      'eslint-react/no-nested-lazy-component-declarations': 'error',
      'eslint-react/no-unnecessary-use-prefix': 'error',
      'eslint-react/no-unused-class-component-members': 'error',
      'eslint-react/no-use-context': 'warn',
      'eslint-react/use-state': 'warn',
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
    files: ['web/**/*.{jsx,tsx}'],
    rules: stylingContractRules,
  },
  {
    files: ['web/**/*.tsx'],
    rules: {
      'dify/prefer-tailwind-icons': [
        'warn',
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
            {
              source: '^@(?<set>heroicons)/react/24/outline$',
              name: '^(?<name>.*)Icon$',
            },
            {
              source: '^@(?<set>heroicons)/react/24/(?<variant>solid)$',
              name: '^(?<name>.*)Icon$',
            },
            {
              source: '^@(?<set>heroicons)/react/(?<variant>\\d+/(?:solid|outline))$',
              name: '^(?<name>.*)Icon$',
            },
          ],
        },
      ],
    },
  },
  {
    files: ['web/**/*.{jsx,tsx}'],
    excludeFiles: ['web/**/__tests__/**', 'web/**/*.spec.{jsx,tsx}', 'web/**/*.test.{jsx,tsx}'],
    rules: {
      'dify/no-always-open-overlay': 'error',
      'dify/no-redundant-cursor-pointer': 'error',
      'dify/require-title-for-truncated-text': 'warn',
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

/** Component and hook style rules specific to `packages/dify-ui`. */
export const difyUiComponentReactOverride = {
  files: ['packages/dify-ui/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}'],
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
    'eslint-react/no-context-provider': 'off',
    'eslint-react/no-use-context': 'off',
  },
} satisfies OxlintOverride

/** Storybook lint overrides for `packages/dify-ui` stories and Storybook config files. */
export const difyUiStorybookOverrides = [
  {
    files: ['packages/dify-ui/**/*.stories.{jsx,tsx}'],
    rules: storyStylingContractRules,
  },
  {
    files: ['packages/dify-ui/**/*.{stories,story}.{js,cjs,mjs,jsx,ts,tsx}'],
    rules: {
      ...storybookStoryRules,
      'import/no-anonymous-default-export': 'off',
      'react/rules-of-hooks': 'off',
    },
  },
  {
    files: ['packages/dify-ui/**/.storybook/main.{js,cjs,mjs,ts}'],
    rules: {
      'storybook/no-uninstalled-addons': ['error', { packageJsonLocation: difyUiPackageJson }],
    },
  },
] satisfies OxlintOverride[]
