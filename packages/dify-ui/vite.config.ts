import path from 'node:path'
import { configDefaults, defineConfig, lazyPlugins } from 'vite-plus'
import { playwright } from 'vite-plus/test/browser-playwright'
import packageJson from './package.json' with { type: 'json' }

const isCI = !!process.env.CI

function createTailwindPlugins() {
  return lazyPlugins(async () => {
    const { default: tailwindcss } = await import('@tailwindcss/vite')
    return [tailwindcss()]
  })
}

const stylesheetExport = './styles.css'

const packEntry = Object.fromEntries(
  Object.entries(packageJson.exports)
    .filter(([, source]) => /^\.\/src\/.+\.tsx?$/.test(source))
    .map(([subpath, source]) => [`${subpath.slice(2)}/index`, source]),
)

export default defineConfig({
  pack: {
    entry: packEntry,
    unbundle: true,
    platform: 'browser',
    dts: true,
    exports: {
      devExports: true,
      customExports: (exports, { isPublish }) => ({
        ...exports,
        [stylesheetExport]: isPublish ? './dist/styles/styles.css' : './src/styles/styles.css',
      }),
    },
    copy: [
      { from: 'src/styles/*.css', to: 'dist/styles' },
      { from: 'src/themes/*.css', to: 'dist/themes' },
    ],
    inputOptions: {
      checks: { moduleLevelDirective: false },
    },
    publint: { level: 'suggestion' },
    attw: { profile: 'esm-only', level: 'error', excludeEntrypoints: [stylesheetExport] },
  },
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
      '**/packages/dify-ui/vitest.visual.css',
      '**/packages/dify-ui/vitest.visual.setup.ts',
      '**/packages/dify-ui/vitest.icons.ts',
      '**/packages/dify-ui/src/{styles,themes}/**',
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
      exclude: ['src/**/__tests__/**', 'src/themes/**', 'src/styles/**'],
      reporter: isCI ? ['json', 'json-summary'] : ['text', 'json', 'json-summary'],
    },
    projects: [
      {
        extends: true,
        plugins: createTailwindPlugins(),
        test: {
          name: 'unit',
          globals: true,
          setupFiles: ['./vitest.setup.ts'],
          include: [
            'src/**/__tests__/**/*.spec.{ts,tsx}',
            'test-utils/**/__tests__/**/*.spec.{ts,tsx}',
          ],
          exclude: [...configDefaults.exclude, '**/*.visual.spec.{ts,tsx}'],
          browser: {
            trace: {
              mode: isCI ? 'retain-on-failure' : 'off',
              tracesDir: './.vitest-browser/traces',
            },
          },
        },
      },
      {
        extends: true,
        plugins: createTailwindPlugins(),
        test: {
          name: 'visual',
          globals: true,
          setupFiles: ['./vitest.visual.setup.ts'],
          include: ['src/**/__tests__/**/*.visual.spec.{ts,tsx}'],
          browser: {
            viewport: { width: 1280, height: 720 },
            trace: {
              mode: isCI ? 'retain-on-failure' : 'off',
              tracesDir: './.vitest-browser/traces',
            },
            expect: {
              toMatchScreenshot: {
                comparatorName: 'pixelmatch',
                comparatorOptions: {
                  threshold: 0.1,
                  allowedMismatchedPixelRatio: 0.002,
                  allowedMismatchedPixels: 120,
                },
                screenshotOptions: {
                  animations: 'disabled',
                  caret: 'hide',
                },
                // Linux Chromium is the single baseline source of truth, so omit platform/browser suffixes
                // while preserving component directories (`testFileDirectory`) so `index.visual.spec.tsx` files never collide.
                resolveScreenshotPath: ({
                  arg,
                  ext,
                  root,
                  screenshotDirectory,
                  testFileDirectory,
                  testFileName,
                }) => {
                  const specSubdir = testFileName.replace(/\.visual\.spec\.[jt]sx?$/, '')
                  return specSubdir === 'index'
                    ? path.resolve(root, testFileDirectory, screenshotDirectory, `${arg}${ext}`)
                    : path.resolve(
                        root,
                        testFileDirectory,
                        screenshotDirectory,
                        specSubdir,
                        `${arg}${ext}`,
                      )
                },
              },
            },
          },
        },
      },
    ],
  },
})
