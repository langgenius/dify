/**
 * Shared repository ignore patterns for formatting (`repository.config.ts`),
 * non-code linting (`eslint.ts`), and code linting (`lint.config.ts`).
 */

/** Non-frontend directories excluded from code linting and formatting. */
export const nonFrontendDirectoryIgnores = [
  '.agents/**',
  '.devcontainer/**',
  'api/**',
  'dify-agent/**',
  'docker/**',
  'docs/**',
  'scripts/**/*',
  'sdks/php-client/**',
  'sdks/python-client/**',
]

/** Root and directory non-frontend paths excluded from repository formatting. */
export const nonFrontendIgnores = [
  ...nonFrontendDirectoryIgnores,
  '/*.md',
  'codecov.yml',
  'depot.json',
]

/** Build outputs and generated artifacts shared across formatting and linting. */
export const generatedBuildIgnores = [
  '**/.next/**',
  '**/.vinext/**',
  '**/coverage/**',
  '**/dist/**',
  'e2e/.auth/**',
  'e2e/cucumber-report/**',
  'web/next/**',
  'web/next-env.d.ts',
]

/** Generated TypeScript modules that are excluded from linting and formatting alike. */
const generatedModuleIgnores = [
  'packages/dify-ui-docs/.source/**',
  'packages/dify-ui-docs/src/routeTree.gen.ts',
]

/** Generated and static asset paths excluded from both ESLint and Oxlint. */
export const generatedLintIgnores = [
  ...generatedModuleIgnores,
  'cli/context/**',
  'cli/coverage/**',
  'cli/dist/**',
  'cli/docs/**',
  'web/public/**',
  'web/types/doc-paths.ts',
]

/** Generated and vendored files excluded from Oxfmt formatting. */
export const generatedFormatIgnores = [
  // Preserve the retained Enterprise OpenAPI snapshots verbatim.
  'packages/contracts/generated/enterprise/openapi.gen.json',
  'packages/contracts/generated/enterprise-app-deploy/openapi.gen.json',
  ...generatedBuildIgnores,
  ...generatedModuleIgnores,
  'oxlint-suppressions.json',
  'web/public/embed.min.js',
  'web/public/pdf.worker.min.mjs',
  'web/public/vs/**',
  // Vendored Agent Faces ONNX runtime and model tables are served verbatim.
  'web/public/agent-faces/**',
  // Vendored Emojibase JSON is served verbatim.
  'web/public/emoji/emojibase-*/**',
]

/** Files where Oxfmt output is non-idempotent across runs. */
export const formatterUnstableInputs = ['web/app/components/develop/template/*.mdx']

/** Complete ignore pattern list for Oxlint (`lint.config.ts`). */
export const codeLintIgnores = [
  ...nonFrontendDirectoryIgnores,
  '.claude/**',
  '.github/**',
  '.vscode/**',
  ...generatedBuildIgnores,
  ...generatedLintIgnores,
  '**/*.d.{ts,cts,mts}',
  'packages/contracts/**',
  // Its content mapper composes the console OpenAPI from the Python API; `type-check:contracts` covers it.
  'packages/openapi-content-mapper/examples/repository/**',
]
