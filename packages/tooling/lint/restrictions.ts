import type { OxlintConfig } from 'vite-plus/lint'

type OxlintOverride = NonNullable<OxlintConfig['overrides']>[number]
type RuleEntry = NonNullable<OxlintConfig['rules']>[string]
type RestrictedGlobal = { name: string; message: string }
type RestrictedProperty = { object?: string; property: string; message: string }
type RestrictedImportPath = { name: string; importNames?: string[]; message: string }
type RestrictedImportPattern = { group: string[]; allowTypeImports?: boolean; message: string }
type RestrictedImportOptions = {
  paths?: RestrictedImportPath[]
  patterns?: RestrictedImportPattern[]
}

// Retired thin wrappers must not come back under the same names. Only `service/<name>` paths
// match, so `./plugins` inside `service/console/policies` is unaffected.
const retiredServiceImports: RestrictedImportPattern[] = ['datasets', 'tools', 'plugins'].map(
  (name) => ({
    group: [
      `@/service/${name}`,
      `@/service/${name}/*`,
      `**/service/${name}`,
      `**/service/${name}/*`,
    ],
    message: `Do not import the retired service/${name} module. Use consoleQuery / consoleClient (or marketplaceQuery for marketplace data) from the generated service clients instead.`,
  }),
)

const handwrittenApiMessage =
  'Use generated consoleClient/consoleQuery APIs. New special transports need a scoped lint exception with a concrete reason.'

const rawHttpGlobals: RestrictedGlobal[] = ['fetch', 'XMLHttpRequest'].map((name) => ({
  name,
  message: handwrittenApiMessage,
}))

const rawHttpProperties: RestrictedProperty[] = ['window', 'globalThis', 'global', 'self'].flatMap(
  (object) =>
    ['fetch', 'XMLHttpRequest'].map((property) => ({
      object,
      property,
      message: handwrittenApiMessage,
    })),
)

const rawHttpImports: RestrictedImportPattern = {
  group: [
    'axios',
    'ky',
    'ofetch',
    'node-fetch',
    'cross-fetch',
    'isomorphic-fetch',
    'undici',
    'superagent',
    'http',
    'https',
    'node:http',
    'node:https',
  ].flatMap((name) => [name, `${name}/*`]),
  allowTypeImports: true,
  message: handwrittenApiMessage,
}

/** Override scope matching production source files in `web/` where handwritten HTTP APIs are restricted. */
export const handwrittenApiScope = {
  files: ['web/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}'],
  excludeFiles: [
    'web/**/__tests__/**',
    'web/**/__mocks__/**',
    'web/test/**',
    'web/scripts/**',
    'web/**/*.spec.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'web/**/*.test.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'web/vitest.setup.ts',
    'web/vitest.browser.setup.ts',
  ],
}

/** Restricted import baseline enforced across `web/` TypeScript files. */
export const webBaseRestrictedImports: RestrictedImportOptions = {
  paths: [
    {
      name: '@langgenius/dify-ui/drawer',
      message:
        'Use @langgenius/dify-ui/sheet for side panels. Reserve @langgenius/dify-ui/drawer for gesture-driven bottom sheets or mobile drawers, and add an inline suppression with a reason when gestures are required.',
    },
    {
      name: 'es-toolkit',
      message:
        'Import from an es-toolkit category subpath (for example, `es-toolkit/array`, `es-toolkit/function`, `es-toolkit/object`, `es-toolkit/predicate`, `es-toolkit/string`) instead of the `es-toolkit` root barrel.',
    },
    {
      name: 'es-toolkit/compat',
      message:
        'Import individual functions from `es-toolkit/compat/<fn>` (for example, `es-toolkit/compat/debounce` or `es-toolkit/compat/get`) instead of the `es-toolkit/compat` root barrel.',
    },
    ...[
      'foxact/create-local-storage-state',
      'foxact/create-session-storage-state',
      'foxact/create-storage-hook',
      'foxact/create-storage-state-factory',
      'foxact/use-local-storage',
      'foxact/use-session-storage',
    ].map((name) => ({
      name,
      message:
        'foxact writes its default value to storage on mount. Use createLocalStorageItem or createSessionStorageItem from @/utils/storage.',
    })),
    ...['jotai/utils', 'jotai/vanilla/utils'].map((name) => ({
      name,
      importNames: ['atomWithStorage', 'createJSONStorage', 'unstable_withStorageValidator'],
      message:
        'Use createLocalStorageItem or createSessionStorageItem from @/utils/storage instead of jotai storage helpers. Bridge into Jotai with atomWithLazy and onMount when derived atoms need it.',
    })),
    {
      name: 'next',
      message: 'web is a Vite SPA. Use react-router and React APIs instead of Next.js.',
    },
    {
      name: 'react',
      importNames: ['FC', 'FunctionComponent', 'VFC', 'SFC'],
      message:
        'Do not use React.FC or FunctionComponent. Type component props directly on the parameter.',
    },
  ],
  patterns: [
    {
      group: ['next/*'],
      message:
        'web is a Vite SPA. Use react-router for navigation and links, React.lazy for code splitting, and @/app/components/base/script for scripts.',
    },
    {
      group: ['@base-ui/react', '@base-ui/react/*'],
      message:
        'Do not import Base UI directly in web. Use @langgenius/dify-ui/* primitives instead.',
    },
    {
      group: ['@floating-ui/*'],
      message:
        'Do not import Floating UI directly in web. Use @langgenius/dify-ui/* primitives instead.',
    },
    {
      group: ['@heroicons/react', '@heroicons/react/*'],
      message:
        'Do not import @heroicons/react. Use Remixicon Tailwind CSS icon classes (i-ri-*) instead.',
    },
    {
      group: ['@/service/base', '@/service/base/*', '**/service/base', '**/service/base/*'],
      message:
        'Do not import legacy service/base fetch helpers. Use generated service clients or feature-specific service modules instead.',
    },
    {
      group: ['@/service/fetch', '@/service/fetch/*', '**/service/fetch', '**/service/fetch/*'],
      message:
        'Do not import low-level service/fetch helpers directly. Use generated service clients or feature-specific service modules instead.',
    },
    ...retiredServiceImports,
  ],
}

/** Disallow importing `next-themes` in `web/`. */
export const nextThemesRestrictedImport: RestrictedImportOptions = {
  paths: [
    {
      name: 'next-themes',
      message: 'Use the @/features/theme module instead of next-themes.',
    },
  ],
}

const serviceRelativeRestrictedImports: RestrictedImportOptions = {
  patterns: [
    {
      group: ['./base', './base/*', '../base', '../base/*', '../../base', '../../base/*'],
      message:
        'Do not import legacy service/base fetch helpers. Use generated service clients or feature-specific service modules instead.',
    },
    {
      group: ['./fetch', './fetch/*', '../fetch', '../fetch/*', '../../fetch', '../../fetch/*'],
      message:
        'Do not import low-level service/fetch helpers directly. Use generated service clients or feature-specific service modules instead.',
    },
  ],
}

const distRestrictedImportPattern: RestrictedImportPattern = {
  // Match `dist`, `dist/*`, `./**/dist`, `./**/dist/*`, `../**/dist`, `../**/dist/*`
  // without blocking third-party package subpaths such as `reactflow/dist/style.css`.
  group: ['dist', 'dist/**', './**/dist', './**/dist/**', '../**/dist', '../**/dist/**'],
  message: 'Do not import local `dist` build artifacts directly.',
}

const nodeModulesRestrictedImportPattern: RestrictedImportPattern = {
  group: ['**/node_modules', '**/node_modules/**'],
  message: 'Do not import modules from `node_modules` by path.',
}

const defaultRestrictedImportPatterns: RestrictedImportPattern[] = [
  distRestrictedImportPattern,
  nodeModulesRestrictedImportPattern,
]

const distRestrictedRequirePatterns = [
  'dist',
  'dist/**',
  './dist',
  './dist/**',
  '../dist',
  '../dist/**',
  './**/dist',
  './**/dist/**',
  '../**/dist',
  '../**/dist/**',
]

const nodeModulesRestrictedRequirePatterns = [
  'node_modules',
  'node_modules/**',
  '**/node_modules',
  '**/node_modules/**',
]

/** Default CommonJS `require()` path restrictions preventing direct `dist` or `node_modules` imports. */
export const defaultRestrictedRequires = [
  {
    name: distRestrictedRequirePatterns,
    message: distRestrictedImportPattern.message,
  },
  {
    name: nodeModulesRestrictedRequirePatterns,
    message: nodeModulesRestrictedImportPattern.message,
  },
]

const cliRelativeRestrictedImports: RestrictedImportOptions = {
  patterns: [
    {
      group: ['../**', './*/**', '..'],
      message:
        'Use the @/ (or @test/) alias for parent-directory or nested relative imports; keep ./ only for same-folder siblings.',
    },
  ],
}

/** Compose `no-restricted-imports` rule config with default `dist`/`node_modules` protections. */
export const restrictImports = (...configs: readonly RestrictedImportOptions[]) =>
  [
    'error',
    {
      paths: configs.flatMap((config) => config.paths ?? []),
      patterns: [
        ...defaultRestrictedImportPatterns,
        ...configs.flatMap((config) => config.patterns ?? []),
      ],
    },
  ] satisfies RuleEntry

/** Files permitted to reference marketplace URLs and boundaries in `web/`. */
export const marketplaceBoundaryFiles = [
  'web/env.ts',
  'web/proxy.ts',
  'web/service/**',
  'web/features/marketplace/**',
  'web/app/components/plugins/marketplace/**',
  'web/app/components/plugins/plugin-page/nav-operations.tsx',
  'web/app/components/workflow/block-selector/marketplace-plugin/**',
]

const defaultRestrictedGlobals: RestrictedGlobal[] = [
  { message: 'Use `globalThis` instead.', name: 'global' },
  { message: 'Use `globalThis` instead.', name: 'self' },
]

const storageRestrictedGlobals: RestrictedGlobal[] = [
  {
    name: 'localStorage',
    message:
      'Do not use localStorage directly. Declare the key with createLocalStorageItem from @/utils/storage in a feature-owned module.',
  },
  {
    name: 'sessionStorage',
    message:
      'Do not use sessionStorage directly. Declare the key with createSessionStorageItem from @/utils/storage in a feature-owned module.',
  },
]

/** Compose `no-restricted-globals` rule config on top of default browser/Node global guards. */
export const restrictGlobals = (...lists: readonly RestrictedGlobal[][]) =>
  ['error', ...defaultRestrictedGlobals, ...lists.flat()] satisfies RuleEntry

const defaultRestrictedProperties: RestrictedProperty[] = [
  {
    message: 'Use `Object.getPrototypeOf` or `Object.setPrototypeOf` instead.',
    property: '__proto__',
  },
  { message: 'Use `Object.defineProperty` instead.', property: '__defineGetter__' },
  { message: 'Use `Object.defineProperty` instead.', property: '__defineSetter__' },
  { message: 'Use `Object.getOwnPropertyDescriptor` instead.', property: '__lookupGetter__' },
  { message: 'Use `Object.getOwnPropertyDescriptor` instead.', property: '__lookupSetter__' },
]

// `crypto.randomUUID` exists only in secure contexts, so it is undefined on
// self-hosted consoles opened over plain HTTP. Matching the property alone also
// catches `globalThis.crypto.randomUUID` and optional-call forms.
const insecureContextRestrictedProperties: RestrictedProperty[] = [
  {
    property: 'randomUUID',
    message:
      'crypto.randomUUID is unavailable over plain HTTP (non-secure contexts). Use `v4` from `uuid` instead.',
  },
]

const storageRestrictedProperties: RestrictedProperty[] = [
  {
    object: 'window',
    property: 'localStorage',
    message:
      'Do not use window.localStorage directly. Declare the key with createLocalStorageItem from @/utils/storage in a feature-owned module.',
  },
  {
    object: 'window',
    property: 'sessionStorage',
    message:
      'Do not use window.sessionStorage directly. Declare the key with createSessionStorageItem from @/utils/storage in a feature-owned module.',
  },
  {
    object: 'globalThis',
    property: 'localStorage',
    message:
      'Do not use globalThis.localStorage directly. Declare the key with createLocalStorageItem from @/utils/storage in a feature-owned module.',
  },
  {
    object: 'globalThis',
    property: 'sessionStorage',
    message:
      'Do not use globalThis.sessionStorage directly. Declare the key with createSessionStorageItem from @/utils/storage in a feature-owned module.',
  },
]

const difyUiTestRestrictedProperties: RestrictedProperty[] = [
  {
    property: 'toHaveClass',
    message:
      'Assert observable behavior, roles, attributes, or computed state instead of CSS class names (see packages/dify-ui-docs/content/contributing/testing/index.mdx).',
  },
]

/** Compose `no-restricted-properties` rule config on top of prototype-mutation guards. */
export const restrictProperties = (...lists: readonly RestrictedProperty[][]) =>
  ['error', ...defaultRestrictedProperties, ...lists.flat()] satisfies RuleEntry

/** Package-level boundary overrides for `bin/` and `cli/src/`. */
export const nodePackageBoundaryOverrides = [
  {
    files: ['**/bin/**/*', '**/bin.{js,cjs,mjs,jsx,ts,cts,mts,tsx}'],
    rules: {
      'no-restricted-imports': 'off',
      'node-js/no-restricted-require': 'off',
      'node/no-top-level-await': 'off',
    },
  },
  {
    files: ['cli/src/**/*.ts'],
    rules: {
      'no-restricted-imports': restrictImports(cliRelativeRestrictedImports),
    },
  },
] satisfies OxlintOverride[]

/** Restrictions for `web/service` relative imports and direct `localStorage` and `sessionStorage` access in `web/`. */
export const webServiceAndStorageOverrides = [
  {
    files: ['web/service/**/*.{ts,cts,mts,tsx}'],
    rules: {
      'no-restricted-imports': restrictImports(
        webBaseRestrictedImports,
        nextThemesRestrictedImport,
        serviceRelativeRestrictedImports,
      ),
    },
  },
  {
    files: ['web/**/*.{ts,cts,mts,tsx}'],
    excludeFiles: [
      'web/**/__tests__/**',
      'web/**/*.spec.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      'web/**/*.test.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      'web/**/*.bench.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      'web/**/*.benchmark.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      'web/vitest.setup.ts',
      'web/vitest.browser.setup.ts',
      'web/instrumentation-client.ts',
    ],
    rules: {
      'no-restricted-globals': restrictGlobals(storageRestrictedGlobals),
      'no-restricted-properties': restrictProperties(storageRestrictedProperties),
    },
  },
] satisfies OxlintOverride[]

/** Property restriction forbidding `.toHaveClass` in Dify UI and docs tests. */
export const difyUiTestRestrictionsOverride = {
  files: [
    'packages/dify-ui/**/__tests__/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'packages/dify-ui/**/*.spec.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'packages/dify-ui/**/*.test.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'packages/dify-ui/test-utils/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'packages/dify-ui-docs/**/__tests__/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'packages/dify-ui-docs/**/*.spec.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'packages/dify-ui-docs/**/*.test.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  ],
  rules: {
    'no-restricted-properties': restrictProperties(difyUiTestRestrictedProperties),
  },
} satisfies OxlintOverride

/** Scoped handwritten-API, storage, theme, query-invalidation, and ReactFlow graph-write guards in `web/`. */
export const handwrittenApiPreThemeOverrides = [
  // Apply after the existing Web overrides and preserve their unrelated restrictions.
  {
    ...handwrittenApiScope,
    rules: {
      'no-restricted-globals': restrictGlobals(rawHttpGlobals),
      'no-restricted-properties': restrictProperties(
        rawHttpProperties,
        insecureContextRestrictedProperties,
      ),
      'no-restricted-imports': restrictImports(
        webBaseRestrictedImports,
        nextThemesRestrictedImport,
        { patterns: [rawHttpImports] },
      ),
      'dify/no-handwritten-skeleton': 'error',
      'dify/no-manual-query-key-concat': 'error',
      'dify/no-module-scope-clock': 'error',
      'dify/no-mutation-policy-bypass': 'error',
      'dify/prefer-keep-previous-data-for-key': 'error',
      'dify/prefer-fieldset': 'error',
      'dify/prefer-text-link': 'error',
    },
  },
  {
    ...handwrittenApiScope,
    files: ['web/**/*.{ts,cts,mts,tsx}'],
    excludeFiles: [
      ...handwrittenApiScope.excludeFiles,
      'web/**/*.bench.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      'web/**/*.benchmark.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      'web/instrumentation-client.ts',
    ],
    rules: {
      'no-restricted-globals': restrictGlobals(storageRestrictedGlobals, rawHttpGlobals),
      'no-restricted-properties': restrictProperties(
        storageRestrictedProperties,
        rawHttpProperties,
        insecureContextRestrictedProperties,
      ),
    },
  },
  {
    ...handwrittenApiScope,
    files: ['web/service/**/*.{ts,cts,mts,tsx}'],
    rules: {
      'no-restricted-imports': restrictImports(
        webBaseRestrictedImports,
        nextThemesRestrictedImport,
        serviceRelativeRestrictedImports,
        { patterns: [rawHttpImports] },
      ),
    },
  },
] satisfies OxlintOverride[]
