import fs from 'node:fs'
import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import { tanstackStart } from '@tanstack/react-start/plugin/vite'
import react from '@vitejs/plugin-react'
import { rehypeCodeFromHighlighter } from 'fumadocs-core/mdx-plugins/rehype-code.core'
import { fumadocsMdx } from 'fumadocs-mdx/vite'
import { defineConfig } from 'vite-plus'
import { playwright } from 'vite-plus/test/browser-playwright'
import { readContentSource } from './src/pipeline/content-source'
import { docsHighlighter } from './src/pipeline/highlighter'
import { remarkDocs } from './src/pipeline/remark-docs'
import { docsChecks } from './src/pipeline/vite-plugin'
import { createNavigation } from './src/site/navigation-model'
import { createPaths } from './src/site/paths'
import { siteUrl } from './src/site/seo'

const contentDir = path.resolve(import.meta.dirname, 'content')
const difyUiPackagePath = path.resolve(import.meta.dirname, '../dify-ui/package.json')
const difyUiPackage = JSON.parse(fs.readFileSync(difyUiPackagePath, 'utf8')) as {
  version?: unknown
}
const difyUiVersion =
  typeof difyUiPackage.version === 'string' && difyUiPackage.version.trim() !== ''
    ? difyUiPackage.version.trim()
    : ''

const contentSource = readContentSource(contentDir)
const paths = createPaths(createNavigation(contentSource))
const indexablePaths = new Set(contentSource.getPages().map((page) => page.url))

const pages = [
  ...paths.prerenderPaths().map((page) => ({
    path: page,
    prerender: { crawlLinks: false },
    ...(indexablePaths.has(page) ? {} : { sitemap: { exclude: true } }),
  })),
  {
    path: '/404',
    prerender: { crawlLinks: false, outputPath: '/404.html' },
    sitemap: { exclude: true },
  },
  ...['/robots.txt', '/_redirects'].map((file) => ({
    path: file,
    prerender: { crawlLinks: false },
    sitemap: { exclude: true },
  })),
]

function createMdxPlugin() {
  return fumadocsMdx({
    macro: {
      include: ['src/collections/source.ts'],
    },
    globalOptions: {
      mdxOptions: {
        rehypeCodeOptions: false,
        remarkImageOptions: false,
        remarkPlugins: (plugins) => [[remarkDocs, { contentDir, paths }], ...plugins],
        rehypePlugins: (plugins) => [
          [rehypeCodeFromHighlighter, docsHighlighter, { icon: false }],
          ...plugins,
        ],
      },
    },
  })
}

export default defineConfig({
  define: {
    'import.meta.env.VITE_SITE_URL': JSON.stringify(siteUrl),
    'import.meta.env.VITE_DIFY_UI_VERSION': JSON.stringify(difyUiVersion),
  },
  resolve: {
    tsconfigPaths: true,
  },
  plugins: [
    docsChecks(),
    createMdxPlugin(),
    tailwindcss(),
    tanstackStart({
      pages,
      prerender: {
        enabled: true,
        autoStaticPathsDiscovery: false,
        autoSubfolderIndex: false,
        failOnError: true,
      },
      sitemap: {
        enabled: true,
        host: siteUrl,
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
        define: {
          'import.meta.env.VITE_DIFY_UI_VERSION': JSON.stringify(difyUiVersion),
        },
        plugins: [createMdxPlugin(), tailwindcss(), react()],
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
            provider: playwright({
              launchOptions: {
                args: ['--disable-features=OverlayScrollbar'],
                ...(process.env.CI ? {} : { channel: 'chrome' }),
              },
            }),
            instances: [{ browser: 'chromium' }],
            headless: true,
            screenshotFailures: false,
          },
        },
      },
    ],
  },
})
