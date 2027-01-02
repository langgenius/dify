import type { ESLint } from 'eslint'
import markdown from '@eslint/markdown'
import gitignore from 'eslint-config-flat-gitignore'
import md from 'eslint-markdown'
import jsonc from 'eslint-plugin-jsonc'
import markdownPreferences from 'eslint-plugin-markdown-preferences'
import pnpm from 'eslint-plugin-pnpm'
import yml from 'eslint-plugin-yml'
import { defineConfig, globalIgnores } from 'eslint/config'
import { generatedBuildIgnores, generatedLintIgnores } from './ignores.ts'
import { repositoryRoot } from './paths.ts'
import dify from './plugins/eslint/index.ts'

const codeFiles = '**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}'
const mdPlugin = md as unknown as ESLint.Plugin

export default defineConfig([
  globalIgnores(
    [
      '**/*',
      '!cli/',
      '!cli/**/*',
      '!connectors/',
      '!connectors/**/*',
      '!e2e/',
      '!e2e/**/*',
      '!packages/',
      '!packages/**/*',
      '!sdks/',
      '!sdks/nodejs-client/',
      '!sdks/nodejs-client/package.json',
      '!sdks/nodejs-client/src/',
      '!sdks/nodejs-client/src/**/*',
      '!sdks/nodejs-client/tests/',
      '!sdks/nodejs-client/tests/**/*',
      '!web/',
      '!web/**/*',
      '!eslint.config.mjs',
      '!package.json',
      '!pnpm-workspace.yaml',
      '!vite.config.ts',
    ],
    'Project lint scope',
  ),
  gitignore({
    cwd: repositoryRoot,
    root: true,
    recursive: { skipDirs: ['.venv', 'volumes'] },
  }),
  globalIgnores([codeFiles], 'Code files are handled by Oxlint'),
  globalIgnores(
    [
      '**/.git/**',
      '**/node_modules/**',
      ...generatedBuildIgnores,
      ...generatedLintIgnores,
      // Packaged Claude/Codex plugin docs use inline links consumed directly by plugin hosts.
      'connectors/agent-plugin/**/*.md',
      'packages/contracts/**/*',
      '!packages/contracts/package.json',
    ],
    'Generated and external files',
  ),
  {
    linterOptions: {
      reportUnusedDisableDirectives: 'error',
    },
  },
  {
    files: ['**/*.{json,json5,jsonc}'],
    extends: [jsonc.configs['flat/recommended-with-jsonc']],
    rules: {
      // Formatting rules are handled by Oxfmt.
      'jsonc/quote-props': 'off',
      'jsonc/quotes': 'off',
      'jsonc/space-unary-ops': 'off',
    },
  },
  {
    files: ['**/[jt]sconfig.json', '**/[jt]sconfig.*.json'],
    rules: {
      'jsonc/sort-keys': [
        'error',
        {
          order: ['extends', 'compilerOptions', 'references', 'files', 'include', 'exclude'],
          pathPattern: '^$',
        },
        {
          order: { type: 'asc' },
          pathPattern: '^compilerOptions$',
        },
      ],
    },
  },
  {
    files: ['package.json', '**/package.json'],
    plugins: { pnpm },
    rules: {
      'jsonc/sort-array-values': ['error', { order: { type: 'asc' }, pathPattern: '^files$' }],
      'pnpm/json-enforce-catalog': [
        'error',
        {
          allowedProtocols: ['workspace'],
          autofix: true,
          conflicts: 'error',
          fields: ['dependencies', 'devDependencies', 'optionalDependencies', 'peerDependencies'],
        },
      ],
      'pnpm/json-prefer-workspace-settings': ['error', { autofix: true }],
      'pnpm/json-valid-catalog': ['error', { autofix: true }],
    },
  },
  {
    files: ['**/*.{yml,yaml}'],
    extends: [yml.configs['flat/recommended']],
  },
  {
    files: ['pnpm-workspace.yaml'],
    plugins: { pnpm },
    rules: {
      'pnpm/yaml-enforce-settings': [
        'error',
        {
          settings: {
            catalogMode: 'strict',
            shellEmulator: true,
            trustPolicy: 'no-downgrade',
          },
        },
      ],
      'pnpm/yaml-no-duplicate-catalog-item': 'error',
      'pnpm/yaml-no-unused-catalog-item': 'error',
      'yml/sort-keys': ['error', { order: { type: 'asc' }, pathPattern: '.*' }],
    },
  },
  {
    files: ['**/*.md'],
    extends: [markdown.configs.recommended],
    language: 'markdown/gfm',
    plugins: {
      'markdown-preferences': markdownPreferences,
      md: mdPlugin,
    },
    rules: {
      'markdown/fenced-code-language': 'off',
      'markdown/no-missing-label-refs': 'off',
      'markdown/table-column-count': 'error',
      'markdown-preferences/definitions-last': 'error',
      'markdown-preferences/prefer-link-reference-definitions': ['error', { minLinks: 1 }],
      'markdown-preferences/sort-definitions': 'error',
      'md/no-url-trailing-slash': 'error',
    },
  },
  {
    files: ['web/i18n/locales/**/*.json'],
    plugins: { dify },
    rules: {
      'dify/consistent-placeholders': 'error',
      'dify/i18n-flat-key': 'error',
      'dify/no-extra-keys': 'error',
      'jsonc/sort-keys': 'error',
    },
  },
])
