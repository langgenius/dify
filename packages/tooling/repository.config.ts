import { defineConfig } from 'vite-plus'
import { formatterUnstableInputs, generatedFormatIgnores, nonFrontendIgnores } from './ignores.ts'
import { lintConfig } from './lint.config.ts'

const lintFiles = '*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}'
const eslintFiles = '*.{json,jsonc,json5,md,yml,yaml}'
const formatOnlyFiles = '*.{mdx,css,scss,less,html,vue,svelte,gql,graphql,hbs,handlebars}'
const checkFix = 'vp check --fix --no-error-on-unmatched-pattern'
const formatFix = 'vp fmt --no-error-on-unmatched-pattern'
const eslintFix =
  'eslint --fix --pass-on-unpruned-suppressions --no-error-on-unmatched-pattern --no-warn-ignored'

export default defineConfig({
  lint: lintConfig,
  run: {
    tasks: {
      'check:cached': {
        // Report formatting, lint, and type errors from one run instead of stopping at the first.
        command: ['vp check --continue-on-error', 'eslint --concurrency=auto'],
        cache: {
          env: ['CI', 'NODE_ENV', 'TAILWIND_CANONICAL_CLASSES'],
          // Static checks have no artifacts to restore into the working tree.
          output: [],
        },
      },
      'test:packages': {
        // Run unit tests and asset checks for workspace packages not covered by dedicated CI workflows.
        command: [
          'vp run --filter ./packages/* --filter !@langgenius/dify-ui --filter !@langgenius/dify-ui-docs --filter !@langgenius/dev-proxy --filter !@dify/image-resources --fail-if-no-match --no-bail test',
          'vp run @dify/iconify-collections#check:dimensions',
        ],
        cache: false,
      },
    },
  },
  staged: {
    [lintFiles]: checkFix,
    [eslintFiles]: [eslintFix, formatFix],
    [formatOnlyFiles]: formatFix,
    '.vite-hooks/*': 'sh -n',
    'api/**/*.{py,pyi}': [
      // Format first so fixable long lines do not fail the API's E501 check.
      'uv run --locked --project api --dev ruff format --force-exclude',
      'uv run --locked --project api --dev ruff check --fix --force-exclude',
      'uv run --locked --project api --dev ruff format --force-exclude',
    ],
    'dify-agent/{src,examples,tests,docs}/**/*.py': [
      'uv run --locked --project dify-agent --dev ruff check --fix --force-exclude',
      'uv run --locked --project dify-agent --dev ruff format --force-exclude',
    ],
  },
  fmt: {
    ignorePatterns: [...nonFrontendIgnores, ...generatedFormatIgnores, ...formatterUnstableInputs],
    singleQuote: true,
    semi: false,
    sortImports: {
      groups: [
        'type-import',
        ['type-parent', 'type-sibling', 'type-index', 'type-internal', 'type-subpath'],
        'value-builtin',
        'value-external',
        ['value-internal', 'value-subpath'],
        ['value-parent', 'value-sibling', 'value-index'],
        ['side_effect_style', 'side_effect'],
        'unknown',
      ],
      newlinesBetween: false,
      sortSideEffects: false,
    },
    sortPackageJson: true,
    sortTailwindcss: {
      functions: ['cn', 'clsx', 'cva', 'tw', 'twMerge'],
      preserveDuplicates: false,
      stylesheet: 'web/app/styles/globals.css',
    },
  },
})
