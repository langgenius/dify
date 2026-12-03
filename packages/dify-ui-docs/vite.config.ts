import tailwindcss from '@tailwindcss/vite'
import { tanstackStart } from '@tanstack/react-start/plugin/vite'
import react from '@vitejs/plugin-react'
import { fumadocsMdx } from 'fumadocs-mdx/vite'
import { defineConfig } from 'vite-plus'
import { playwright } from 'vite-plus/test/browser-playwright'
import { docsChecks } from './src/pipeline/vite-plugin'
import { prerenderPaths } from './src/site/paths'

const spaShellPath = '/spa-shell'

const prerendered = new Set([...prerenderPaths(), spaShellPath])

export default defineConfig({
  resolve: {
    tsconfigPaths: true,
  },
  plugins: [
    docsChecks(),
    fumadocsMdx(),
    tailwindcss(),
    tanstackStart({
      pages: prerenderPaths().map((path) => ({
        path,
        prerender: { crawlLinks: !/\.(?:md|txt|json)$/.test(path) },
      })),
      prerender: {
        enabled: true,
        autoStaticPathsDiscovery: false,
        failOnError: true,
        filter: (page) => prerendered.has(page.path),
      },
      spa: {
        enabled: true,
        maskPath: spaShellPath,
      },
      sitemap: {
        enabled: false,
      },
    }),
    react(),
  ],
  test: {
    projects: [
      {
        test: {
          name: 'unit',
          environment: 'node',
          include: ['src/**/__tests__/**/*.spec.ts'],
        },
      },
      {
        extends: false,
        plugins: [tailwindcss(), react()],
        resolve: {
          tsconfigPaths: true,
        },
        test: {
          name: 'browser',
          include: ['src/**/__tests__/**/*.spec.tsx'],
          setupFiles: ['./vitest.setup.ts'],
          browser: {
            enabled: true,
            provider: playwright(process.env.CI ? {} : { launchOptions: { channel: 'chrome' } }),
            instances: [{ browser: 'chromium' }],
            headless: true,
            screenshotFailures: false,
          },
        },
      },
    ],
  },
})
