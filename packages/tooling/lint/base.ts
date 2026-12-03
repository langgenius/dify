import type { OxlintConfig } from 'vite-plus/lint'
import regexp from 'eslint-plugin-regexp'

type OxlintRules = NonNullable<OxlintConfig['rules']>
type OxlintOverride = NonNullable<OxlintConfig['overrides']>[number]

/** Promote preset `'warn'` severities to `'error'` so imported upstream presets match repo policy. */
export const promotePresetWarnings = (rules: Record<string, unknown>): OxlintRules =>
  Object.fromEntries(
    Object.entries(rules).flatMap(([name, entry]) => {
      if (entry === undefined) return []
      if (entry === 'warn') return [[name, 'error']]
      if (Array.isArray(entry) && entry[0] === 'warn') return [[name, ['error', ...entry.slice(1)]]]
      return [[name, entry]]
    }),
  ) as OxlintRules

const regexpRules = promotePresetWarnings(
  Object.fromEntries(
    Object.entries(regexp.configs['flat/recommended'].rules).filter(([name]) =>
      name.startsWith('regexp/'),
    ),
  ),
) satisfies OxlintRules

/** Core JS, Unicorn, Perfectionist, Import, Node, JSDoc, Regexp, and baseline Vitest-off rules. */
export const baseRules = {
  'accessor-pairs': [
    'error',
    {
      enforceForClassMembers: true,
      setWithoutGet: true,
    },
  ],
  'array-callback-return': 'error',
  'block-scoped-var': 'error',
  'default-case-last': 'error',
  eqeqeq: ['error', 'smart'],
  'new-cap': [
    'error',
    {
      capIsNew: false,
      newIsCap: true,
      properties: true,
    },
  ],
  'no-alert': 'error',
  'no-array-constructor': 'error',
  'no-cond-assign': ['error', 'always'],
  'no-console': [
    'error',
    {
      allow: ['warn', 'error'],
    },
  ],
  'no-control-regex': 'off',
  'no-empty': [
    'error',
    {
      allowEmptyCatch: true,
    },
  ],
  'no-extend-native': 'error',
  'no-extra-bind': 'error',
  'no-fallthrough': 'error',
  'no-labels': [
    'error',
    {
      allowLoop: false,
      allowSwitch: false,
    },
  ],
  'no-lone-blocks': 'error',
  'no-multi-str': 'error',
  'no-new': 'error',
  'no-new-func': 'error',
  'no-new-wrappers': 'error',
  'no-proto': 'error',
  'no-prototype-builtins': 'error',
  'no-redeclare': [
    'error',
    {
      builtinGlobals: false,
    },
  ],
  'no-regex-spaces': 'error',
  'no-self-assign': [
    'error',
    {
      props: true,
    },
  ],
  'no-self-compare': 'error',
  'no-sequences': 'error',
  'no-template-curly-in-string': 'error',
  'no-throw-literal': 'error',
  'no-unexpected-multiline': 'error',
  'no-unmodified-loop-condition': 'error',
  'no-unneeded-ternary': [
    'error',
    {
      defaultAssignment: false,
    },
  ],
  'no-unused-expressions': [
    'error',
    {
      allowShortCircuit: true,
      allowTaggedTemplates: true,
      allowTernary: true,
    },
  ],
  'no-unused-vars': [
    'error',
    {
      args: 'after-used',
      argsIgnorePattern: '^_',
      caughtErrors: 'none',
      fix: {
        imports: 'safe-fix',
        variables: 'off',
      },
      ignoreRestSiblings: true,
      vars: 'all',
      varsIgnorePattern: '^_',
    },
  ],
  'no-use-before-define': [
    'error',
    {
      classes: false,
      functions: false,
      variables: true,
    },
  ],
  'no-useless-call': 'error',
  'no-useless-computed-key': 'error',
  'no-useless-constructor': 'error',
  'no-useless-return': 'error',
  'no-var': 'error',
  'object-shorthand': [
    'error',
    'always',
    {
      avoidQuotes: true,
      ignoreConstructors: false,
    },
  ],
  'prefer-arrow-callback': [
    'error',
    {
      allowNamedFunctions: false,
      allowUnboundThis: true,
    },
  ],
  'prefer-const': [
    'error',
    {
      destructuring: 'all',
      ignoreReadBeforeAssign: true,
    },
  ],
  'prefer-exponentiation-operator': 'error',
  'prefer-promise-reject-errors': 'error',
  'prefer-regex-literals': [
    'error',
    {
      disallowRedundantWrapping: true,
    },
  ],
  'prefer-rest-params': 'error',
  'prefer-spread': 'error',
  'prefer-template': 'error',
  'symbol-description': 'error',
  'unicode-bom': ['error', 'never'],
  'use-isnan': [
    'error',
    {
      enforceForIndexOf: true,
      enforceForSwitchCase: true,
    },
  ],
  'valid-typeof': [
    'error',
    {
      requireStringLiterals: true,
    },
  ],
  'vars-on-top': 'error',
  yoda: ['error', 'never'],
  'unicorn/consistent-empty-array-spread': 'error',
  'unicorn/error-message': 'error',
  'unicorn/escape-case': 'error',
  'unicorn/new-for-builtins': 'error',
  'unicorn/no-abusive-eslint-disable': 'error',
  'unicorn/no-instanceof-builtins': 'error',
  'unicorn/no-new-buffer': 'error',
  'unicorn/prefer-dom-node-text-content': 'error',
  'unicorn/prefer-includes': 'error',
  'unicorn/prefer-node-protocol': 'error',
  'unicorn/prefer-number-properties': 'error',
  'unicorn/prefer-type-error': 'error',
  'unicorn/throw-new-error': 'error',
  'dify/require-i18n-namespace': 'error',
  'dify/require-t-function-namespace': 'error',
  'perfectionist/sort-exports': [
    'error',
    {
      order: 'asc',
      type: 'natural',
    },
  ],
  'perfectionist/sort-named-exports': [
    'error',
    {
      order: 'asc',
      type: 'natural',
    },
  ],
  'perfectionist/sort-named-imports': [
    'error',
    {
      order: 'asc',
      type: 'natural',
    },
  ],
  'import/consistent-type-specifier-style': ['error', 'prefer-top-level'],
  // TypeScript validates default and namespace exports with full module resolution.
  'import/default': 'off',
  'import/first': 'error',
  'import/namespace': 'off',
  'import/no-duplicates': 'error',
  'import/no-mutable-exports': 'error',
  'import/no-named-default': 'error',
  'node/handle-callback-err': ['error', '^(err|error)$'],
  'node/no-exports-assign': 'error',
  'node/no-new-require': 'error',
  'node/no-path-concat': 'error',
  'node/no-top-level-await': 'error',
  'node-js/no-deprecated-api': 'error',
  'node-js/prefer-global/buffer': ['error', 'never'],
  'node-js/process-exit-as-throw': 'error',
  'jsdoc/check-access': 'error',
  'jsdoc/check-property-names': 'error',
  // Files use tool tags such as `@vitest-environment` and `@fileoverview`.
  'jsdoc/check-tag-names': 'off',
  'jsdoc/empty-tags': 'error',
  'jsdoc/implements-on-classes': 'error',
  'jsdoc/no-defaults': 'error',
  'jsdoc/require-param-name': 'error',
  'jsdoc/require-property': 'error',
  'jsdoc/require-property-description': 'error',
  'jsdoc/require-property-name': 'error',
  'jsdoc/require-returns-description': 'error',
  // TypeScript return types already document yielded generator values.
  'jsdoc/require-yields': 'off',
  // Vitest assertion-placement rules belong only to test files; non-test test helpers use `off` here.
  'vitest/expect-expect': 'off',
  'vitest/no-conditional-tests': 'off',
  'vitest/no-disabled-tests': 'off',
  'vitest/no-standalone-expect': 'off',
  'vitest/require-mock-type-parameters': 'off',
  'vitest/require-to-throw-message': 'off',
  'vitest/valid-title': 'off',
  ...regexpRules,
  'no-undef': 'error',
} satisfies OxlintRules

/** Overrides for test files, scripts/configs, nested CLIs, and CLI output packages. */
export const baseToolingOverrides = [
  {
    files: [
      '**/__tests__/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      '**/*.spec.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      '**/*.test.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      '**/*.bench.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      '**/*.benchmark.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    ],
    rules: {
      'vitest/consistent-test-it': [
        'error',
        {
          fn: 'it',
          withinDescribe: 'it',
        },
      ],
      'vitest/expect-expect': [
        'error',
        {
          assertFunctionNames: ['expect*', 'assert*'],
          additionalTestBlockFunctions: ['describeVisual'],
        },
      ],
      'vitest/no-duplicate-hooks': 'error',
      'vitest/no-identical-title': 'error',
      'vitest/no-import-node-test': 'error',
      'vitest/no-standalone-expect': [
        'error',
        {
          additionalTestBlockFunctions: ['describeVisual'],
        },
      ],
      'vitest/prefer-hooks-in-order': 'error',
      'vitest/valid-expect': [
        'error',
        {
          maxArgs: 2,
        },
      ],
      'no-unused-expressions': 'off',
      'node/no-top-level-await': 'off',
    },
  },
  {
    files: [
      '**/scripts/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      '**/*.config.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      '**/*.config.*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    ],
    rules: {
      'no-console': 'off',
      'node/no-top-level-await': 'off',
    },
  },
  {
    files: [
      '**/cli/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      '**/cli.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    ],
    rules: {
      'no-console': 'off',
      'node/no-top-level-await': 'off',
    },
    excludeFiles: ['cli/**'],
  },
  {
    // Dedicated CLI migration package whose command output is written to stdout/stderr.
    files: [
      'packages/migrate-no-unchecked-indexed-access/src/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    ],
    rules: {
      'no-console': 'off',
    },
  },
] satisfies OxlintOverride[]
