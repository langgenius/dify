// @vitest-environment node

import type { Rolldown } from 'vite'
import fs from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { collectRoutePreloads } from '../document'

const root = fs.mkdtempSync(path.join(tmpdir(), 'dify-web-document-'))
const appDir = path.join(root, 'app')

/** Vite marks generated modules with a leading null byte; they have no file. */
function localeBundleChunk(fileName: string, locale: string) {
  const id = `\0virtual:i18n-locale-bundle/${locale}`
  return {
    type: 'chunk',
    fileName,
    facadeModuleId: id,
    moduleIds: [id],
    imports: [] as string[],
    isEntry: false,
  } as unknown as Rolldown.OutputChunk
}

/** Writes a module and returns the chunk it is built into, named after the last path segments. */
function chunk(fileName: string, module: string, { source = '', imports = [] as string[] } = {}) {
  const id = path.join(root, module)
  fs.mkdirSync(path.dirname(id), { recursive: true })
  fs.writeFileSync(id, source)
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

it('lists the layouts, shared files, API contracts and translations of each route', () => {
  const contract = (name: string) =>
    chunk(`${name}.js`, `contracts/generated/api/console/${name}/orpc.gen.ts`)
  const callsTags = { source: 'consoleQuery.tags.get.queryOptions()' }
  const chunks = [
    chunk('entry.js', 'index.html', { imports: ['react.js'] }),
    chunk('react.js', 'react.ts'),
    contract('system-features'),
    contract('tags'),
    chunk('console.js', 'app/console-route.tsx'),
    chunk('shared.js', 'app/shared.tsx', callsTags),
    chunk('app-layout.js', 'app/(console)/app/[appId]/layout.tsx'),
    chunk('logs.js', 'app/(console)/app/[appId]/logs/page.tsx', { imports: ['shared.js'] }),
    chunk('signin.js', 'app/(auth)/signin/page.tsx', callsTags),
    chunk('de.js', 'i18n/locale-resources/de-DE.ts'),
    localeBundleChunk('de-bundle.js', 'de-DE'),
  ]

  const { files, routes, translations } = collectRoutePreloads(
    Object.fromEntries(chunks.map((item) => [item.fileName, item])),
    appDir,
    '/base/',
  )
  const filesByRoute = Object.fromEntries(
    routes.map(([route, indexes]) => [route, new Set(indexes.map((index) => files[index]))]),
  )

  const entry = ['/base/entry.js', '/base/react.js', '/base/system-features.js']
  expect(filesByRoute).toEqual({
    '/app/:appId/logs': new Set([
      '/base/app-layout.js',
      '/base/console.js',
      '/base/entry.js',
      '/base/logs.js',
      '/base/react.js',
      '/base/shared.js',
      '/base/system-features.js',
      '/base/tags.js',
    ]),
    '/signin': new Set([...entry, '/base/signin.js']),
  })
  expect(
    translations.map((group) => ({ routes: group.routes, file: files[group.files['de-DE']!] })),
  ).toEqual([
    { routes: ['/signin'], file: '/base/de.js' },
    { routes: ['/app/:appId/logs'], file: '/base/de-bundle.js' },
  ])
})
