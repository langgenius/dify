import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { configDefaults, defineConfig, lazyPlugins } from 'vite-plus'
import { playwright } from 'vite-plus/test/browser-playwright'

const dirname = path.dirname(fileURLToPath(import.meta.url))
const configDir = path.join(dirname, '.storybook')
const isCI = !!process.env.CI
// `@storybook/addon-vitest`'s VitestManager sets `VITEST_STORYBOOK=true` and renames every
// `storybookTest({ configDir })` project to `storybook:<configDir>`. Skip `storybook-dark`
// inside that managed runner so Vitest does not reject duplicate names before filtering.
const vitestStorybookEnv = process.env.VITEST_STORYBOOK?.toLowerCase()
const isStorybookManagedRunner = Boolean(
  vitestStorybookEnv && vitestStorybookEnv !== 'false' && vitestStorybookEnv !== '0',
)

/** Create a Storybook Vitest project with scoped failure screenshots enabled. */
function createStorybookProject({
  name,
  initialGlobals,
  setupFiles,
}: {
  name: string
  initialGlobals?: Record<string, string>
  setupFiles?: string[]
}) {
  return {
    extends: true as const,
    plugins: lazyPlugins(async () => {
      const { storybookTest } = await import('@storybook/addon-vitest/vitest-plugin')
      return [storybookTest({ configDir, ...(initialGlobals ? { initialGlobals } : {}) })]
    }),
    test: {
      name,
      // `@storybook/addon-vitest` resets `api.allowWrite` to `false`, which blocks writing failure screenshots.
      api: { allowWrite: true },
      browser: {
        // Vitest 5.1 built-in `screenshotFailures` keys paths by `basename(filepath)` and shares one
        // `attachmentsDir` across projects, so `vitest.storybook.setup.ts` captures scoped paths instead.
        screenshotFailures: false,
      },
      setupFiles: ['./vitest.storybook.setup.ts', ...(setupFiles ?? [])],
    },
  }
}

export default defineConfig({
  plugins: lazyPlugins(async () => {
    const { default: react } = await import('@vitejs/plugin-react')
    return [react()]
  }),
  resolve: {
    tsconfigPaths: true,
  },
  test: {
    // `--changed` follows source imports, so dependency inputs rerun every test.
    forceRerunTriggers: [
      ...configDefaults.forceRerunTriggers,
      '**/pnpm-lock.yaml',
      '**/pnpm-workspace.yaml',
      '**/patches/**',
      // `tsconfigPaths` resolves aliases from these files.
      '**/packages/dify-ui/tsconfig.json',
      '**/packages/tsconfig/**',
      // The setup file loads global styles through CSS imports, which the module graph does not track.
      '**/packages/dify-ui/vitest.css',
      '**/packages/dify-ui/src/{styles,themes,plugins}/**',
    ],
    browser: {
      enabled: true,
      provider: playwright(),
      instances: [{ browser: 'chromium' }],
      headless: true,
      screenshotFailures: true,
    },
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,tsx}'],
      exclude: [
        'src/**/*.stories.{ts,tsx}',
        'src/**/__tests__/**',
        'src/themes/**',
        'src/styles/**',
      ],
      reporter: isCI ? ['json', 'json-summary'] : ['text', 'json', 'json-summary'],
    },
    projects: [
      {
        extends: true,
        plugins: lazyPlugins(async () => {
          const { default: tailwindcss } = await import('@tailwindcss/vite')
          return [tailwindcss()]
        }),
        test: {
          name: 'unit',
          globals: true,
          setupFiles: ['./vitest.setup.ts'],
          include: ['src/**/__tests__/**/*.spec.{ts,tsx}'],
          browser: {
            trace: {
              mode: isCI ? 'retain-on-failure' : 'off',
              tracesDir: './.vitest-browser/traces',
            },
          },
        },
      },
      createStorybookProject({ name: 'storybook' }),
      ...(isStorybookManagedRunner
        ? []
        : [
            createStorybookProject({
              name: 'storybook-dark',
              initialGlobals: { theme: 'dark' },
              setupFiles: ['./vitest.storybook-dark.setup.ts'],
            }),
          ]),
    ],
  },
})
