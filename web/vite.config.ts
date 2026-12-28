import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { configDefaults, defineConfig, lazyPlugins } from 'vite-plus'
import { playwright } from 'vite-plus/test/browser-playwright'
import { discoverExtensionPackages, resolveEnabledExtensionIds } from './extensions/catalog.ts'
import languages from './i18n/languages.ts'
import { customI18nHmrPlugin } from './plugins/vite/custom-i18n-hmr.ts'
import { documentPlugin } from './plugins/vite/document.ts'
import { extensionsPlugin } from './plugins/vite/extensions.ts'
import { i18nAnalysisPlugin } from './plugins/vite/i18n-analysis.ts'
import { routesFromManifest } from './plugins/vite/i18n-analysis/routes.ts'
import { i18nLocaleFilesPlugin } from './plugins/vite/i18n-locale-files.ts'
import { getRootClientInjectTarget } from './plugins/vite/inject-target.ts'
import { extractRouteManifest, routeManifestPlugin } from './plugins/vite/route-manifest.ts'
import { spaDevPlugin } from './plugins/vite/spa-html.ts'
import { loadServerEnvFiles } from './server/load-env.ts'

const projectRoot = fileURLToPath(new URL('.', import.meta.url))
const repoRoot = path.resolve(projectRoot, '..')
const extensionPackages = discoverExtensionPackages(repoRoot)
const enabledExtensionIds = resolveEnabledExtensionIds(
  process.env.DIFY_EXTENSIONS,
  extensionPackages,
)
const isCI = !!process.env.CI
const coverageSourceExtensions = ['js', 'jsx', 'ts', 'tsx', 'mjs', 'mts', 'cjs', 'cts'] as const
const coverageOnlyExecuted = process.env.DIFY_TEST_COVERAGE_ONLY_EXECUTED === 'true'
// For builds whose revision another build already checks. Only the exact value `true` opts out.
const skipI18nAnalysis = process.env.DIFY_SKIP_I18N_ANALYSIS === 'true'
const enabledLocalesDirs = [
  fileURLToPath(new URL('./i18n/locales', import.meta.url)),
  ...enabledExtensionIds
    .map((extId) => extensionPackages[extId]?.localesDir)
    .filter((dir): dir is string => Boolean(dir)),
]
const localeFiles = () =>
  i18nLocaleFilesPlugin({
    localesDirs: enabledLocalesDirs,
    locales: languages.languages.filter(({ supported }) => supported).map(({ value }) => value),
    defaultLocale: 'en-US',
  })
const rootClientInjectTarget = getRootClientInjectTarget(projectRoot)
// Spec harnesses read mutable locals while rendering and expect every rerender to see the new value,
// which React Compiler caches. Compile only the code under test.
const compilerTestExclude = [
  /\/node_modules\//,
  /\/(?:__tests__|__mocks__)\//,
  /\.(?:spec|test)\.[jt]sx?$/,
  /\/web\/test\//,
]
const browserTestPattern = '{app,features}/**/*.browser.spec.{ts,tsx}'
const extensionBrowserTestPattern = '../packages/extensions/*/src/**/*.browser.spec.{ts,tsx}'
const extensionUnitTestPattern = '../packages/extensions/*/src/**/*.{spec,test}.{ts,tsx}'
// `--changed` follows source imports, so inputs outside the module graph rerun every test.
// Keep coverage-counted sources out of `?raw` imports: those report zero lines.
const forceRerunTriggers = [
  ...configDefaults.forceRerunTriggers,
  '**/pnpm-lock.yaml',
  '**/pnpm-workspace.yaml',
  '**/patches/**',
  // `tsconfigPaths` resolves aliases from these files.
  '**/web/tsconfig.json',
  '**/packages/tsconfig/**',
  // Specs read these from disk or copy them into a temporary project.
  '**/web/public/embed{,.min}.js',
  '**/web/public/logo/logo.svg',
  '**/web/index.html',
  '**/web/i18n/locales/*/{skill,deployments}.json',
  '**/web/i18n/lib.client.ts',
  '**/web/app/routes/title.ts',
  '**/web/app/routes/*.routes.ts',
  '**/web/app/routes/router.ts',
  '**/web/scripts/check-i18n{.js,-values.ts}',
  '**/api/controllers/console/wraps.py',
  '**/api/services/knowledge_rate_limit_service.py',
  // Browser setup loads global styles through CSS imports, which the module graph does not track.
  '**/web/app/styles/**',
  '**/web/themes/**',
  '**/web/app/components/base/premium-badge/index.css',
  '**/packages/dify-ui/src/{styles,themes,plugins}/**',
]

export default defineConfig(({ mode }) => {
  const isTest = mode === 'test'
  // Read like the server does: Vite ranks `.env.production` and `.env.local` the other way around.
  const targetEnv = { ...process.env }
  if (!isTest) loadServerEnvFiles({ envDir: projectRoot, nodeEnv: mode, targetEnv })
  const basePath = (targetEnv.NEXT_PUBLIC_BASE_PATH ?? '').replace(/\/$/, '')

  return {
    base: basePath ? `${basePath}/` : '/',
    build: {
      outDir: 'dist/client',
      // The CSP allows fonts from the same origin only, so they must not become data URIs.
      assetsInlineLimit: (filePath) => (/\.(?:woff2?|ttf|otf)$/.test(filePath) ? false : undefined),
      // Match package.json's browserslist; these targets support native top-level await.
      target: ['chrome111', 'edge111', 'firefox128', 'safari16.4', 'ios16.4'],
    },
    environments: {
      // Only the browser build: a Cloudflare Worker must keep the exports of its entry.
      client: {
        build: {
          // Files import each other through this map instead of by content hash. Without it, one edit
          // renames half of the files, and returning visitors download them again.
          chunkImportMap: true,
          rolldownOptions: {
            // `inlineChunks` requires an explicit value; nothing imports the exports of our entry.
            preserveEntrySignatures: false,
            output: {
              codeSplitting: {
                // Code shared by lazy routes otherwise becomes hundreds of tiny files, which queue up on
                // HTTP/1.1 because browsers open six connections per host. Copies share one module state.
                inlineChunks: { maxSize: 30 * 1024 },
              },
            },
          },
        },
      },
    },
    plugins: lazyPlugins(async () => {
      const { default: react } = await import('@vitejs/plugin-react')

      if (isTest)
        return [
          extensionsPlugin(repoRoot, enabledExtensionIds, extensionPackages),
          localeFiles(),
          routeManifestPlugin(projectRoot, { enabledExtensionIds, extensionPackages }),
          react({ compiler: true, exclude: compilerTestExclude }),
        ]

      const [{ default: tailwindcss }, { default: Inspect }] = await Promise.all([
        import('@tailwindcss/vite'),
        import('vite-plugin-inspect'),
      ])

      return [
        extensionsPlugin(repoRoot, enabledExtensionIds, extensionPackages),
        localeFiles(),
        routeManifestPlugin(projectRoot, { enabledExtensionIds, extensionPackages }),
        !skipI18nAnalysis &&
          i18nAnalysisPlugin({
            localesDirs: enabledLocalesDirs,
            routes: () =>
              routesFromManifest(
                extractRouteManifest(projectRoot, { enabledExtensionIds, extensionPackages })
                  .routes,
                ['app/routes/root.tsx'],
              ),
            adapters: [
              { module: 'i18n/lib.client.ts', exportName: 'useTranslation', namespaceArgument: 0 },
              { module: 'i18n/translation.ts', exportName: 'getTranslation', namespaceArgument: 0 },
              {
                module: 'app/routes/title.ts',
                exportName: 'routeTitle',
                namespaceArgument: 0,
                selectorArgument: 1,
              },
            ],
          }),
        Inspect(),
        tailwindcss(),
        react({ compiler: true }),
        spaDevPlugin(projectRoot),
        documentPlugin(projectRoot, { enabledExtensionIds, extensionPackages }),
        customI18nHmrPlugin({
          injectTarget: rootClientInjectTarget,
          localesDirs: enabledLocalesDirs,
        }),
      ]
    }),
    resolve: {
      tsconfigPaths: true,
      dedupe: ['react', 'react-dom'],
      alias: [
        { find: '~@', replacement: projectRoot },
        {
          find: '@dify/web-sdk/contracts',
          replacement: path.join(repoRoot, 'packages/web-sdk/src/contracts.ts'),
        },
        {
          find: '@dify/web-sdk/testing-browser',
          replacement: path.join(projectRoot, 'test/sdk-testing-browser.ts'),
        },
        {
          find: '@dify/web-sdk/testing',
          replacement: path.join(projectRoot, 'test/sdk-testing.ts'),
        },
        { find: '@dify/web-sdk', replacement: path.join(projectRoot, 'sdk') },
      ],
    },
    ...(!isTest
      ? {
          optimizeDeps: {
            exclude: [
              // Keep skipToken shared by the unbundled React Query and oRPC clients.
              '@tanstack/react-query',
              '@tanstack/query-core',
              // Its WASM file imports the JS glue by path. Pre-bundling inlines a second copy of the
              // glue, and only that copy gets the WASM memory.
              'loro-crdt',
            ],
          },
          server: {
            port: 3000,
          },
        }
      : {}),

    // Vitest config
    test: {
      // Vitest 5 stores Browser Mode failure screenshots as attachments; CI uploads this directory on failure.
      attachmentsDir: './.vitest-browser/attachments',
      forceRerunTriggers,
      // boundary: Monaco's word highlighter schedules work on a 50 ms `Delayer` after cursor, focus
      // and content changes and never handles the promise it returns, so disposing an editor inside
      // that window rejects it with Monaco's `CancellationError`, which Monaco treats as expected.
      // Browser specs unmount right after their last interaction, so ignore only that rejection.
      onUnhandledError: (error) =>
        !(
          error.name === 'Canceled' &&
          error.message === 'Canceled' &&
          error.stack?.includes('/vs/editor/editor.main.js:')
        ),
      coverage: {
        provider: 'v8',
        // Unit uploads establish the full source denominator; browser uploads add executed code.
        include: coverageOnlyExecuted
          ? undefined
          : [`**/*.{${coverageSourceExtensions.join(',')}}`],
        reporter: isCI ? ['json', 'json-summary'] : ['text', 'html', 'json', 'json-summary'],
        exclude: [
          // When `include` is unset so Vitest skips scanning untested files, exclude non-JS/TS
          // assets (JSON, CSS, SVG, etc.) so V8 coverage does not try to AST-parse or report them.
          ...(coverageOnlyExecuted
            ? [`**/!(${coverageSourceExtensions.map((ext) => `*.${ext}`).join('|')})`]
            : []),
          // Test infrastructure and examples do not belong in the source denominator.
          '**/{__tests__,__mocks__}/**',
          '**/*.{spec,test}.*',
          'test/**',
          'vitest*.setup.ts',
          // Declarations, generated sources, tool configuration, and build output.
          '**/*.d.{ts,mts,cts}',
          '**/*.{generated,gen}.*',
          'types/doc-paths.ts',
          '*.config.*',
          '.*/**',
          '**/dist/**',
          '{coverage,build,out}/**',
          // Keep public/embed.js, but omit its minified copy and vendored workers/editor.
          'public/**/*.min.{js,mjs}',
          'public/vs/**',
        ],
      },
      projects: [
        {
          extends: true,
          test: {
            name: 'unit',
            pool: 'threads',
            environment: 'happy-dom',
            globals: true,
            setupFiles: ['./vitest.setup.ts'],
            include: [...configDefaults.include, extensionUnitTestPattern],
            exclude: [...configDefaults.exclude, browserTestPattern, extensionBrowserTestPattern],
            server: {
              deps: {
                inline: ['nuqs', 'react-router'],
              },
            },
          },
        },
        {
          extends: true,
          define: {
            'process.env': '{}',
          },
          plugins: lazyPlugins(async () => {
            const { default: tailwindcss } = await import('@tailwindcss/vite')
            return [tailwindcss()]
          }),
          optimizeDeps: {
            include: [
              '@base-ui/react/collapsible',
              '@base-ui/react/fieldset',
              '@base-ui/react/number-field',
              '@base-ui/react/popover',
              '@base-ui/react/slider',
              '@lexical/react/LexicalExtensionComposer',
              '@sentry/react',
              'agentation',
              'dayjs/plugin/relativeTime',
              'dayjs/plugin/timezone',
              'dayjs/plugin/utc',
              'es-toolkit/function',
              'jotai/react/utils',
              'nuqs/adapters/react-router/v8',
              'react-dom/client',
              'react-i18next/initReactI18next',
              'react-router',
              'vite-plus/test/browser',
            ],
          },
          test: {
            name: 'browser',
            globals: true,
            setupFiles: ['./vitest.browser.setup.ts'],
            include: [browserTestPattern, extensionBrowserTestPattern],
            browser: {
              enabled: true,
              // Pin what the host machine would otherwise decide, so local runs match CI.
              provider: playwright({
                // `TZ` instead of `timezoneId`: a context override would block the
                // per-spec `Emulation.setTimezoneOverride` behind `emulateTimezone`.
                launchOptions: { env: { ...process.env, TZ: 'UTC' } },
                contextOptions: {
                  locale: 'en-US',
                  reducedMotion: 'reduce',
                },
              }),
              instances: [{ browser: 'chromium' }],
              // Vitest's default, stated so specs and the setup file share one documented size.
              viewport: { width: 414, height: 896 },
              headless: true,
              // Keep application maps and mapped error stacks without sending dependency maps.
              dependencySourcemaps: false,
              screenshotFailures: true,
              trace: {
                // Recording zips every test on the Vitest main thread, even with
                // retain-on-failure, and roughly doubles CI time. Failure screenshots remain.
                mode: 'off',
                screenshots: false,
                tracesDir: './.vitest-browser/traces',
              },
            },
          },
        },
      ],
    },
  }
})
