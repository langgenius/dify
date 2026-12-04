import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import { tanstackStart } from '@tanstack/react-start/plugin/vite'
import react from '@vitejs/plugin-react'
import { rehypeCodeFromHighlighter } from 'fumadocs-core/mdx-plugins/rehype-code.core'
import { fumadocsMdx } from 'fumadocs-mdx/vite'
import { defineConfig } from 'vite-plus'
import { playwright } from 'vite-plus/test/browser-playwright'
import { docsHighlighter } from './src/pipeline/highlighter'
import { remarkDocs } from './src/pipeline/remark-docs'
import { docsChecks } from './src/pipeline/vite-plugin'
import { prerenderPaths } from './src/site/paths'

const contentDir = path.resolve(import.meta.dirname, 'content')

const spaShellPath = '/spa-shell'

const prerendered = new Set([...prerenderPaths(), spaShellPath])

export default defineConfig({
  resolve: {
    tsconfigPaths: true,
  },
  plugins: [
    docsChecks(),
    fumadocsMdx({
      macro: {
        include: ['src/collections/source.ts'],
      },
      globalOptions: {
        mdxOptions: {
          rehypeCodeOptions: false,
          remarkImageOptions: false,
          remarkPlugins: (plugins) => [[remarkDocs, { contentDir }], ...plugins],
          rehypePlugins: (plugins) => [
            [rehypeCodeFromHighlighter, docsHighlighter, { icon: false }],
            ...plugins,
          ],
        },
      },
    }),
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
          dedupe: ['react', 'react-dom'],
        },
        optimizeDeps: {
          include: [
            'fumadocs-core/search/client',
            'fumadocs-core/search/client/orama-static',
            'fumadocs-core/search/server',
          ],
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
