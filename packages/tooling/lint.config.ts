import type { OxlintConfig } from 'vite-plus/lint'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { codeLintIgnores } from './ignores.ts'
import { jsxA11yRules } from './lint/a11y.ts'
import { baseRules, baseToolingOverrides } from './lint/base.ts'
import {
  allowedInlineDisableRules,
  restrictedDisableHints,
  testAllowedInlineDisableRules,
  testAndTypeContractFiles,
  testBanTsCommentRule,
} from './lint/governance.ts'
import {
  difyUiComponentReactOverride,
  reactCompilerRules,
  webReactOverrides,
} from './lint/react.ts'
import {
  defaultRestrictedRequires,
  difyUiTestRestrictionsOverride,
  handwrittenApiPreThemeOverrides,
  handwrittenApiScope,
  marketplaceBoundaryFiles,
  nextThemesRestrictedImport,
  nodePackageBoundaryOverrides,
  restrictGlobals,
  restrictImports,
  restrictProperties,
  webBaseRestrictedImports,
  webExtensionHostRestrictedImports,
  webServiceAndStorageOverrides,
} from './lint/restrictions.ts'
import { stylingContractRules, tailwindOverrides } from './lint/styling-contracts.ts'
import {
  coreTypeAwareTypeScriptRules,
  globalTypeScriptOverride,
  jsDisableTypeCheckedOverride,
  strictTypeScriptOverride,
  webSwitchExhaustivenessRule,
} from './lint/typescript.ts'
import { repositoryRoot } from './paths.ts'

export { jsxA11yRules, stylingContractRules }

/** Root Oxlint configuration assembled from modular domain rules and scoped overrides under `./lint/`. */
export const lintConfig = {
  categories: {
    correctness: 'error',
  },
  env: {
    builtin: true,
    es2026: true,
    browser: true,
    node: true,
  },
  ignorePatterns: codeLintIgnores,
  plugins: ['import', 'jsdoc', 'jsx-a11y', 'node', 'react', 'typescript', 'unicorn', 'vitest'],
  // Keep JavaScript plugins ordered by rule namespace. The `-js` aliases distinguish
  // plugins that supplement an active native Oxlint plugin with the same namespace.
  jsPlugins: [
    '@shadcn/lint',
    '@tanstack/eslint-plugin-query',
    'eslint-plugin-better-tailwindcss',
    {
      name: 'dify',
      specifier: './plugins/eslint/index.ts',
    },
    {
      name: 'eslint-react',
      specifier: '@eslint-react/eslint-plugin',
    },
    'eslint-plugin-no-barrel-files',
    {
      name: 'node-js',
      specifier: 'eslint-plugin-n',
    },
    'eslint-plugin-perfectionist',
    'eslint-plugin-regexp',
  ].map((plugin) =>
    typeof plugin === 'string'
      ? fileURLToPath(import.meta.resolve(plugin))
      : { ...plugin, specifier: fileURLToPath(import.meta.resolve(plugin.specifier)) },
  ),
  options: {
    reportUnusedDisableDirectives: 'error',
    respectEslintDisableDirectives: false,
    typeAware: true,
    typeCheck: true,
  },
  settings: {
    'better-tailwindcss': {
      cwd: path.resolve(repositoryRoot, 'web'),
      entryPoint: 'app/styles/globals.css',
      rootFontSize: 16,
      // The defaults only match exact names such as `className`; also check prefixed ones
      // such as `triggerClassName`. `handleClassName` stays physical because React Flow
      // places node handles by physical side in both directions.
      selectors: {
        extends: [
          {
            kind: 'variable',
            name: '^\\w+ClassNames?$',
            match: [{ type: 'strings' }, { type: 'objectValues' }],
          },
          { kind: 'attribute', name: '^(?!handleClassName$)\\w+ClassNames?$' },
          {
            kind: 'attribute',
            name: '^(?!handleClassName$)\\w+ClassNames?$',
            match: [{ type: 'strings' }],
          },
        ],
      },
    },
    'react-x': {
      additionalStateHooks: '/^use\\w*State(?:s)?|useAtom$/u',
    },
  },
  rules: {
    ...baseRules,
    'no-restricted-globals': restrictGlobals(),
    'no-restricted-imports': restrictImports(),
    'no-restricted-properties': restrictProperties(),
    'node-js/no-restricted-require': ['error', defaultRestrictedRequires],
    'dify/no-file-wide-disable': 'error',
    'dify/no-restricted-disable': [
      'error',
      {
        allow: allowedInlineDisableRules,
        hints: restrictedDisableHints,
      },
    ],
    'dify/require-disable-directive-description': 'error',
    ...reactCompilerRules,
    ...coreTypeAwareTypeScriptRules,
    ...jsxA11yRules,
  },
  overrides: [
    // Tailwind class canonicalization & logical property contracts (web + dify-ui)
    ...tailwindOverrides,
    // Global TypeScript baseline and plain-JS type-checked rule exclusions
    jsDisableTypeCheckedOverride,
    globalTypeScriptOverride,
    // Vitest suites, script/config entrypoints, CLI utilities, and package boundaries
    ...baseToolingOverrides,
    ...nodePackageBoundaryOverrides,
    // Shared Web + Dify UI React rules, TanStack Query, icons, overlays, and styling contracts
    ...webReactOverrides,
    // Web TypeScript import boundaries, storage guards, and service relative import guards
    {
      files: ['web/**/*.{ts,cts,mts,tsx}', 'packages/extensions/**/*.{ts,cts,mts,tsx}'],
      rules: {
        'no-restricted-imports': restrictImports(
          webBaseRestrictedImports,
          nextThemesRestrictedImport,
        ),
        'typescript/switch-exhaustiveness-check': webSwitchExhaustivenessRule,
        'dify/no-cross-domain-parent-imports': 'error',
        'dify/prefer-relative-child-imports': 'error',
      },
    },
    ...webServiceAndStorageOverrides,
    // Dify UI component rules, strict unsafe TypeScript packages, and test boundaries
    difyUiComponentReactOverride,
    strictTypeScriptOverride,
    difyUiTestRestrictionsOverride,
    // Apply after the existing Web overrides and preserve their unrelated restrictions.
    ...handwrittenApiPreThemeOverrides,
    {
      ...handwrittenApiScope,
      excludeFiles: [...handwrittenApiScope.excludeFiles, ...marketplaceBoundaryFiles],
      rules: {
        'dify/marketplace-boundary': 'error',
      },
    },
    {
      ...handwrittenApiScope,
      rules: {
        'dify/no-test-imports-in-prod': 'error',
      },
    },
    {
      // Barrel-free vertical module boundaries; App Router route files are exempted inside the rule.
      ...handwrittenApiScope,
      rules: {
        'dify/feature-boundary': 'error',
      },
    },
    {
      ...handwrittenApiScope,
      excludeFiles: [
        ...handwrittenApiScope.excludeFiles,
        'web/service/query-invalidation.ts',
        'web/service/console/mutation-invalidation.ts',
      ],
      rules: {
        'dify/prefer-invalidate-query-keys': 'error',
      },
    },
    {
      ...handwrittenApiScope,
      files: ['web/app/components/{workflow,workflow-app}/**/*.{ts,tsx}'],
      excludeFiles: [
        ...handwrittenApiScope.excludeFiles,
        'web/app/components/workflow/collaboration/**',
        'web/app/components/workflow/hooks/use-collaborative-workflow.ts',
        'web/app/components/workflow/workflow-preview/**',
      ],
      rules: {
        'dify/no-raw-reactflow-graph-write': 'error',
      },
    },
    {
      // Allow extension host modules, Vite plugins, tests, and transitional new-rag files to reference @dify-ext/*.
      files: [
        'web/extensions/**/*.{ts,cts,mts,tsx}',
        'web/plugins/vite/**/*.{ts,cts,mts,tsx}',
        'web/features/new-rag/**/*.{ts,cts,mts,tsx}',
        'web/**/__tests__/**/*.{ts,cts,mts,tsx}',
        'web/**/*.spec.{ts,tsx}',
        'web/**/*.test.{ts,tsx}',
      ],
      excludeFiles: ['web/service/**'],
      rules: {
        'no-restricted-imports': restrictImports(
          webExtensionHostRestrictedImports,
          nextThemesRestrictedImport,
        ),
      },
    },
    {
      // Extension boundary: packages/extensions/* (including tests) must only consume CE through @dify/web-sdk/*.
      files: ['packages/extensions/**/*.{ts,cts,mts,tsx}'],
      rules: {
        'no-restricted-imports': restrictImports(
          webExtensionHostRestrictedImports,
          nextThemesRestrictedImport,
          {
            patterns: [
              {
                group: ['@/*', '~@/*', '**/web/app/*', '**/web/features/*', '**/web/service/*'],
                message:
                  'Extension packages must not import CE internals directly. Import host capabilities from @dify/web-sdk/*, @dify/contracts/*, or @langgenius/dify-ui/*.',
              },
            ],
          },
        ),
      },
    },
    {
      // Extension production code must not import test-only utilities.
      files: ['packages/extensions/**/*.{ts,cts,mts,tsx}'],
      excludeFiles: [
        'packages/extensions/**/__tests__/**',
        'packages/extensions/**/*.spec.{ts,tsx}',
        'packages/extensions/**/*.test.{ts,tsx}',
      ],
      rules: {
        'no-restricted-imports': restrictImports(
          webExtensionHostRestrictedImports,
          nextThemesRestrictedImport,
          {
            patterns: [
              {
                group: ['@/*', '~@/*', '**/web/app/*', '**/web/features/*', '**/web/service/*'],
                message:
                  'Extension packages must not import CE internals directly. Import host capabilities from @dify/web-sdk/*, @dify/contracts/*, or @langgenius/dify-ui/*.',
              },
              {
                group: ['@dify/web-test-utils', '@dify/web-test-utils/*'],
                message:
                  'Extension production code must not import test-only helpers from @dify/web-test-utils.',
              },
            ],
          },
        ),
      },
    },
    {
      // Unit tests run in happy-dom/node and must not import vitest/browser helpers.
      files: ['packages/extensions/**/*.spec.{ts,tsx}', 'packages/extensions/**/*.test.{ts,tsx}'],
      excludeFiles: ['packages/extensions/**/*.browser.spec.{ts,tsx}'],
      rules: {
        'no-restricted-imports': restrictImports(
          webExtensionHostRestrictedImports,
          nextThemesRestrictedImport,
          {
            patterns: [
              {
                group: ['@/*', '~@/*', '**/web/app/*', '**/web/features/*', '**/web/service/*'],
                message:
                  'Extension tests must not import CE internals directly. Import test helpers from @dify/web-test-utils.',
              },
              {
                group: ['@dify/web-test-utils/browser'],
                message:
                  'Non-browser unit tests must not import @dify/web-test-utils/browser (it loads vitest/browser). Use @dify/web-test-utils instead.',
              },
            ],
          },
        ),
      },
    },
    {
      // `activeExtensions` is a build-time constant array from `virtual:dify-extensions`,
      // so iterating its flattened extension lists calls React hooks in a fixed order every render.
      files: ['web/extensions/registry.ts'],
      rules: {
        'react-hooks/rules-of-hooks': 'off',
      },
    },
    {
      // Host SDK facade intentionally re-exports stable host capabilities for extensions.
      files: ['web/sdk/**/*.{ts,tsx}', 'web/test/sdk-testing*.ts'],
      rules: {
        'no-barrel-files/no-barrel-files': 'off',
      },
    },
    {
      // Keep test-only inline suppressions and @ts-expect-error type-contract assertions scoped to tests.
      files: testAndTypeContractFiles,
      rules: {
        'dify/no-restricted-disable': [
          'error',
          {
            allow: testAllowedInlineDisableRules,
            hints: restrictedDisableHints,
          },
        ],
        'typescript/ban-ts-comment': testBanTsCommentRule,
      },
    },
  ],
} satisfies OxlintConfig
