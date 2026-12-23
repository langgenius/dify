import type { HtmlTagDescriptor, Plugin, Rolldown } from 'vite'
import type { RoutePreloads } from '../../utils/document-markers.ts'
import { createHash } from 'node:crypto'
import path from 'node:path'
import { BUILD_ID_META_NAME, ROUTE_PRELOADS_TYPE } from '../../utils/document-markers.ts'
import { getBundledLocale } from './i18n-locale-bundles.ts'

type Bundle = Record<string, Rolldown.OutputAsset | Rolldown.OutputChunk>
type Chunk = Rolldown.OutputChunk

const SIGNED_IN_DIRECTORIES = new Set(['(console)', 'account'])
const LOCALE_RESOURCES_RE = /\/i18n\/locale-resources\/([^/]+)\.ts$/

/** `app/(auth)/reset/[token]` serves `/reset/:token`. */
const toRoutePath = (directory: string) =>
  `/${directory
    .split('/')
    .filter((segment) => segment && !/^\(.+\)$/.test(segment))
    .map((segment) =>
      /^\[?\[\.\.\./.test(segment) ? '*' : segment.replace(/^\[(.+)\]$/, (_, name) => `:${name}`),
    )
    .join('/')}`

/**
 * Lists the files each `page.tsx` needs, following the directory layout the router mirrors. A route
 * missing here still works; its files only load later.
 */
export function collectRoutePreloads(bundle: Bundle, appDir: string, base = '/'): RoutePreloads {
  const chunks = Object.values(bundle).filter((output): output is Chunk => output.type === 'chunk')
  const chunkByFile = new Map(chunks.map((chunk) => [chunk.fileName, chunk]))
  const routeChunks = new Map<string, Chunk>()
  const namespaceChunks = new Map<string, Chunk>()
  const localeBundleChunks = new Map<string, Chunk>()
  for (const chunk of chunks) {
    const module = chunk.facadeModuleId
    if (!module) continue
    routeChunks.set(path.relative(appDir, module), chunk)
    const locale = LOCALE_RESOURCES_RE.exec(module)?.[1]
    if (locale) namespaceChunks.set(locale, chunk)
    const bundledLocale = getBundledLocale(module)
    if (bundledLocale) localeBundleChunks.set(bundledLocale, chunk)
  }

  const collect = (chunk: Chunk | undefined, files: Set<string>) => {
    if (!chunk || files.has(chunk.fileName)) return
    files.add(chunk.fileName)
    chunk.viteMetadata?.importedCss.forEach((file) => files.add(file))
    chunk.imports.forEach((file) => collect(chunkByFile.get(file), files))
  }
  const entryFiles = new Set<string>()
  chunks.filter((chunk) => chunk.isEntry).forEach((chunk) => collect(chunk, entryFiles))

  const fileIndexes = new Map<string, number>()
  const getIndex = (file: string) => {
    if (!fileIndexes.has(file)) fileIndexes.set(file, fileIndexes.size)
    return fileIndexes.get(file)!
  }
  const routes: RoutePreloads['routes'] = []
  const namespaceRoutes: string[] = []
  const localeBundleRoutes: string[] = []
  for (const [module, page] of routeChunks) {
    if (path.basename(module) !== 'page.tsx' || module.startsWith('..')) continue
    const directory = path.dirname(module)
    const segments = directory.split('/')
    const files = new Set(entryFiles)
    if (segments[0] === '(console)') collect(routeChunks.get('console-route.tsx'), files)
    segments.forEach((_, index) =>
      collect(routeChunks.get(`${segments.slice(0, index + 1).join('/')}/layout.tsx`), files),
    )
    collect(page, files)
    const routePath = toRoutePath(directory)
    routes.push([routePath, Array.from(files, getIndex)])
    if (segments[0] === '(auth)') namespaceRoutes.push(routePath)
    // The route loaders wait for the whole bundle but only request it once the entry runs.
    if (SIGNED_IN_DIRECTORIES.has(segments[0]!)) localeBundleRoutes.push(routePath)
  }
  const getFilesByLocale = (chunksByLocale: Map<string, Chunk>) =>
    Object.fromEntries(
      Array.from(chunksByLocale, ([locale, chunk]) => [locale, getIndex(chunk.fileName)]),
    )
  const translations = [
    { routes: namespaceRoutes, files: getFilesByLocale(namespaceChunks) },
    { routes: localeBundleRoutes, files: getFilesByLocale(localeBundleChunks) },
  ]
  return {
    files: Array.from(fileIndexes.keys(), (file) => base + file),
    routes,
    translations,
  }
}

export function documentPlugin(appDir: string): Plugin {
  let base = '/'
  return {
    name: 'dify-document',
    apply: 'build',
    configResolved(config) {
      base = config.base
    },
    transformIndexHtml: {
      order: 'post',
      handler(source, { bundle }) {
        if (!bundle) return
        // A stylesheet in the head would keep the startup screen of `index.html` off the screen.
        // The app still waits for it: browsers run module scripts after pending stylesheets.
        const styles: string[] = []
        const html = source
          .replace(/[ \t]*<link rel="stylesheet"[^>]*>\n?/g, (link) => {
            styles.push(link)
            return ''
          })
          .replace('</body>', () => `${styles.join('')}</body>`)
        const buildId = createHash('sha256')
          .update(Object.keys(bundle).sort().join())
          .digest('hex')
          .slice(0, 16)
        const tags: HtmlTagDescriptor[] = [
          { tag: 'meta', attrs: { name: BUILD_ID_META_NAME, content: buildId }, injectTo: 'head' },
          {
            tag: 'script',
            attrs: { type: ROUTE_PRELOADS_TYPE },
            children: JSON.stringify(collectRoutePreloads(bundle, appDir, base)),
            injectTo: 'head',
          },
        ]
        return { html, tags }
      },
    },
  }
}
