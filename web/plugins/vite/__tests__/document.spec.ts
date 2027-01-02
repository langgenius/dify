// @vitest-environment node

import type { Rolldown } from 'vite'
import type { RouteManifestNode } from '../../../app/routes/handle'
import fs from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { collectRoutePreloads } from '../document'

const root = fs.mkdtempSync(path.join(tmpdir(), 'dify-web-document-'))

const asset = (fileName: string) => ({ type: 'asset', fileName }) as Rolldown.OutputAsset

/** Writes a module and returns the chunk it is built into. */
function chunk(fileName: string, module: string, { imports = [] as string[] } = {}) {
  const id = path.join(root, module)
  fs.mkdirSync(path.dirname(id), { recursive: true })
  fs.writeFileSync(id, '')
  return {
    type: 'chunk',
    fileName,
    facadeModuleId: id,
    moduleIds: [id],
    imports,
    isEntry: fileName === 'entry.js',
  } as unknown as Rolldown.OutputChunk
}

afterAll(() => fs.rmSync(root, { recursive: true, force: true }))

it('lists the layouts, detail sidebars, shared files and translations of each manifest route', () => {
  const chunks = [
    chunk('entry.js', 'index.html', { imports: ['react.js'] }),
    chunk('react.js', 'react.ts'),
    chunk('console.js', 'app/routes/console/console-layout.tsx'),
    chunk('shared.js', 'app/shared.tsx'),
    chunk('app-layout.js', 'app/routes/console/app-detail/app-detail-layout.tsx'),
    chunk('app-sidebar.js', 'app/components/app-sidebar/app-detail-sidebar.tsx'),
    chunk('logs.js', 'app/routes/console/app-detail/logs.route.tsx', { imports: ['shared.js'] }),
    chunk('integrations.js', 'app/routes/console/integrations/integrations.route.tsx'),
    chunk('auth-layout.js', 'app/routes/auth/auth-layout.tsx'),
    chunk('signin.js', 'app/routes/auth/signin/signin.route.tsx'),
    asset('assets/i18n/de-DE.1a2b.json'),
    asset('assets/i18n/de-DE.1a2b/common.json'),
  ]

  const manifest: RouteManifestNode[] = [
    {
      preloadModules: ['app/routes/auth/auth-layout.tsx'],
      children: [
        { path: 'forgot-password' },
        {
          path: 'signin',
          preloadModules: ['app/routes/auth/signin/signin.route.tsx'],
        },
      ],
    },
    {
      preloadModules: ['app/routes/console/console-layout.tsx'],
      i18nPreload: 'bundle',
      children: [
        {
          path: 'app/:appId',
          preloadModules: [
            'app/routes/console/app-detail/app-detail-layout.tsx',
            'app/components/app-sidebar/app-detail-sidebar.tsx',
          ],
          children: [
            {
              path: 'logs',
              preloadModules: ['app/routes/console/app-detail/logs.route.tsx'],
            },
          ],
        },
        {
          path: 'integrations',
          children: [
            {
              path: '*',
              preloadModules: ['app/routes/console/integrations/integrations.route.tsx'],
            },
          ],
        },
        { path: '*', i18nPreload: 'none' },
      ],
    },
  ]

  const { files, routes, translations } = collectRoutePreloads(
    Object.fromEntries(chunks.map((item) => [item.fileName, item])),
    root,
    '/base/',
    manifest,
  )
  const filesByRoute = Object.fromEntries(
    routes.map(([route, indexes]) => [route, new Set(indexes.map((index) => files[index]))]),
  )

  const entry = ['/base/entry.js', '/base/react.js']
  expect(filesByRoute).toEqual({
    '/app/:appId/logs': new Set([
      '/base/app-layout.js',
      '/base/app-sidebar.js',
      '/base/console.js',
      '/base/entry.js',
      '/base/logs.js',
      '/base/react.js',
      '/base/shared.js',
    ]),
    '/integrations/*': new Set([...entry, '/base/console.js', '/base/integrations.js']),
    '/signin': new Set([...entry, '/base/auth-layout.js', '/base/signin.js']),
  })
  expect(translations.routes).toEqual(['/app/:appId/logs', '/integrations/*'])
  expect(Object.keys(translations.files)).toEqual(['de-DE'])
  expect(files[translations.files['de-DE']!]).toBe('/base/assets/i18n/de-DE.1a2b.json')
})
