import type { KnipConfig } from 'knip'

/**
 * @see https://knip.dev/reference/configuration
 */
const config: KnipConfig = {
  compilers: {
    mdx: true,
  },
  // Shipped by `vite-plus` and hoisted to the root through `publicHoistPattern`.
  ignoreBinaries: ['tsrs'],
  workspaces: {
    web: {
      entry: [
        'app/entry-client.tsx!',
        // Route modules export `generateMetadata` / `metadata` consumed dynamically via `app/router-lazy.ts`.
        'app/**/{page,layout}.tsx!',
        // Loaded by the OpenAPI Vite plugin next to `routes.openapi-source`.
        'service/console/routes.openapi-source.config.ts!',
        'server/node.ts!',
        'server/worker.ts!',
        'scripts/**/*.{js,ts,mjs}',
        'bin/**/*.{js,ts,mjs}',
        'tsslint.config.ts',
        'dev-proxy.config.ts',
        // Cloudflare Workers build (`build:cloudflare`), passed to Vite with --config.
        // A production build target, so it stays an entry under `knip --production`.
        'vite.cloudflare.config.ts!',
        // Public surface consumed by the standalone Marketplace host.
        // The `!` suffix keeps these entries in `knip --production`.
        'app/components/plugins/marketplace/detail-dialog/image-preview-message.ts!',
        'app/components/plugins/marketplace/standalone/server.ts!',
        'app/components/plugins/marketplace/standalone/client.ts!',
      ],
      project: [
        '**/*.{js,mjs,cjs,jsx,ts,tsx,mts,cts,css,mdx}!',
        '!**/__mocks__/**!',
        '!**/__tests__/**!',
        '!plugins/**!',
        '!test/**!',
        '!vitest.browser.setup.ts!',
        '!vitest.setup.ts!',
      ],
      ignore: ['public/**'],
      ignoreFiles: ['i18n/locale-resources/*.ts'],
      ignoreDependencies: ['@iconify-json/*'],
    },
    'packages/dev-proxy': {
      // Paired with `vite-plus` (`vp pack` / `vp test`) via catalog override.
      ignoreDependencies: ['vite'],
    },
    'packages/dify-ui': {
      // Compile-only type contract fixtures included in tsconfig without Vitest `.spec.` suffix.
      entry: ['src/**/__tests__/types.tsx'],
      // Resolved by path in `scripts/generate-icons.ts` and by `@egoist/tailwindcss-icons` in `vitest.icons.ts`.
      ignoreDependencies: ['@iconify-json/ri'],
    },
    'packages/dify-ui-docs': {
      // Demos are imported by the content/**/index.mdx pages that reference them, and `attributes.ts` beside a page
      // is loaded by the API reference pipeline at build time; knip follows neither.
      // The font stylesheet is linked by URL in the root route, and package scripts are run via `vpx`.
      entry: [
        'content/**/demos/*.tsx',
        'content/**/attributes.ts',
        'public/fonts/paper-mono.css',
        'scripts/check-static-output.ts',
        'scripts/export-package-docs.ts',
      ],
      // Icons are loaded dynamically by `@egoist/tailwindcss-icons` `getIconCollections(['ri'])` in `src/styles/icons.ts`.
      // tsrs is shipped by `vite-plus` and hoisted to the root through `publicHoistPattern`.
      ignoreDependencies: ['@iconify-json/ri', 'tsrs'],
    },
    'packages/image-resources': {
      // Paired with `vite-plus` (`vp test`) via catalog override.
      ignoreDependencies: ['vite'],
    },
    'packages/jotai-tanstack-form': {
      // Paired with `vite-plus` (`vp test`) via catalog override.
      ignoreDependencies: ['vite'],
    },
    'packages/nuqs-jotai': {
      // Paired with `vite-plus` (`vp test`) via catalog override.
      ignoreDependencies: ['vite'],
    },
    'packages/openapi-content-mapper': {
      entry: [
        // Standalone TypeScript 7.1 content-mapper examples checked by `type-check` / `type-check:contracts`.
        'examples/*/*.ts',
        // Local VS Code navigation extension entry (`vscode/package.json#main`).
        'vscode/extension.cjs',
      ],
      // Provided at runtime by the VS Code extension host.
      ignoreDependencies: ['vscode'],
      // Knip's TypeScript plugin parses `contentMappers[].package: '../..'` in example tsconfigs as an npm dependency.
      ignoreUnresolved: ['../..'],
    },
    'packages/tooling': {
      // Loaded dynamically via path resolution in `scripts/lint-a11y.ts` for `dify-web#lint:a11y`.
      entry: ['a11y.config.ts'],
      // Loaded dynamically via `.map(import.meta.resolve)` in `lint.config.ts#jsPlugins`.
      ignoreDependencies: [
        '@eslint-react/eslint-plugin',
        'eslint-plugin-better-tailwindcss',
        'eslint-plugin-n',
        'eslint-plugin-no-barrel-files',
        'eslint-plugin-perfectionist',
      ],
    },
  },
  /// keep-sorted
  rules: {
    binaries: 'warn',
    catalog: 'error',
    cycles: 'error',
    dependencies: 'error',
    devDependencies: 'warn',
    duplicates: 'error',
    enumMembers: 'error',
    exports: 'error',
    files: 'error',
    namespaceMembers: 'error',
    nsExports: 'error',
    nsTypes: 'error',
    optionalPeerDependencies: 'error',
    types: 'error',
    unlisted: 'error',
    unresolved: 'error',
  },
}

export default config
