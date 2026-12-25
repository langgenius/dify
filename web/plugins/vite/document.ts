import type { HtmlTagDescriptor, Plugin, Rolldown } from 'vite'
import type { I18nPreloadKind, RouteManifestNode } from '../../app/routes/handle.ts'
import type { RoutePreloads } from '../../utils/document-markers.ts'
import { createHash } from 'node:crypto'
import path from 'node:path'
import { BUILD_ID_META_NAME, ROUTE_PRELOADS_TYPE } from '../../utils/document-markers.ts'
import { getBundledLocale } from './i18n-locale-bundles.ts'
import { extractRouteManifest } from './route-manifest.ts'

type Bundle = Record<string, Rolldown.OutputAsset | Rolldown.OutputChunk>
type Chunk = Rolldown.OutputChunk

const LOCALE_RESOURCES_RE = /\/i18n\/locale-resources\/([^/]+)\.ts$/

function joinRoutePath(parent: string, segment?: string): string {
  if (!segment) return parent || '/'
  if (parent === '/' || !parent) return `/${segment}`
  return `${parent}/${segment}`
}

/**
 * Lists the files each route in `routeManifest` needs for its first render. Derived directly from
 * the single-source-of-truth route manifest rather than scanning directory names.
 */
export function collectRoutePreloads(
  bundle: Bundle,
  projectRoot: string,
  base = '/',
  manifestRoutes: readonly RouteManifestNode[] = extractRouteManifest(projectRoot).routes,
): RoutePreloads {
  const chunks = Object.values(bundle).filter((output): output is Chunk => output.type === 'chunk')
  const chunkByFile = new Map(chunks.map((chunk) => [chunk.fileName, chunk]))
  const chunkByModule = new Map<string, Chunk>()
  const namespaceChunks = new Map<string, Chunk>()
  const localeBundleChunks = new Map<string, Chunk>()

  for (const chunk of chunks) {
    const module = chunk.facadeModuleId
    if (!module) continue
    if (!module.startsWith('\0')) {
      const relativeModule = path.relative(projectRoot, module).replaceAll('\\', '/')
      if (!relativeModule.startsWith('..')) chunkByModule.set(relativeModule, chunk)
    }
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

  const visit = (
    nodes: readonly RouteManifestNode[],
    parentPath: string,
    inheritedModules: readonly string[],
    inheritedI18n: I18nPreloadKind,
  ) => {
    for (const node of nodes) {
      const routePath = node.index ? parentPath || '/' : joinRoutePath(parentPath, node.path)
      const modules = node.preloadModules
        ? [...inheritedModules, ...node.preloadModules]
        : inheritedModules
      const i18nPreload = node.i18nPreload ?? inheritedI18n

      if (node.children) {
        visit(node.children, routePath, modules, i18nPreload)
        continue
      }

      // Skip root catch-all 404s and pure redirect routes that have no page chunk of their own.
      // Nested splat routes (e.g. `/integrations/*`, `/templates/*`) have real page chunks and stay.
      if (routePath === '/*' || !node.preloadModules?.length) continue

      const files = new Set(entryFiles)
      for (const modulePath of modules) collect(chunkByModule.get(modulePath), files)
      routes.push([routePath, Array.from(files, getIndex)])

      if (i18nPreload === 'namespaces') namespaceRoutes.push(routePath)
      else if (i18nPreload === 'bundle') localeBundleRoutes.push(routePath)
    }
  }

  visit(manifestRoutes, '', [], 'none')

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

export function documentPlugin(projectRoot: string): Plugin {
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
            children: JSON.stringify(collectRoutePreloads(bundle, projectRoot, base)),
            injectTo: 'head',
          },
        ]
        return { html, tags }
      },
    },
  }
}
