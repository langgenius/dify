import type { RoutePreloads } from '@/utils/document-markers'
import { matchRoutes } from 'react-router'
import { ROUTE_PRELOADS_TYPE } from '@/utils/document-markers'

const ROUTE_PRELOADS_RE = new RegExp(`<script type="${ROUTE_PRELOADS_TYPE}">(.*?)</script>`, 's')
const IMPORT_MAP_TAG = '<script type="importmap">'

function getDestination(file: string) {
  if (file.endsWith('.css')) return 'style'
  return file.endsWith('.json') ? 'fetch' : 'script'
}

// Not `modulepreload`: browsers without support for multiple import maps ignore a map that follows
// the first module request, and these links come before it to fit in the first packets.
const toLink = (file: string) =>
  `<link rel="preload" as="${getDestination(file)}" crossorigin href="${file}">`

function parseTemplate(source: string) {
  const match = ROUTE_PRELOADS_RE.exec(source)
  if (!match) return { source, html: source }
  const html = source.replace(match[0], '')
  const preloads = JSON.parse(match[1]!) as RoutePreloads
  const routes = preloads.routes.map(([path, files]) => ({
    path,
    files,
    ...(path !== '*' ? { caseSensitive: true } : undefined),
  }))
  return { source, html, preloads: { ...preloads, routes } }
}

let template: ReturnType<typeof parseTemplate> | undefined

/**
 * Turns the build's list of route files into preload links for the requested route. The browser then
 * downloads the page code together with the entry instead of after running it.
 */
export function injectRoutePreloads(
  source: string,
  request: { pathname: string; locale: string } | undefined,
): string {
  if (template?.source !== source) template = parseTemplate(source)
  const { html, preloads } = template
  if (!request || !preloads) return html

  const route = matchRoutes(preloads.routes, request.pathname)?.at(-1)?.route
  if (!route) return html

  const translationFile = preloads.translations.routes.includes(route.path)
    ? preloads.translations.files[request.locale]
    : undefined
  const links = [...route.files, ...(translationFile === undefined ? [] : [translationFile])]
    .map((index) => toLink(preloads.files[index]!))
    .join('')
  return html.replace(IMPORT_MAP_TAG, () => links + IMPORT_MAP_TAG)
}
