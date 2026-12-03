import type { NavigationEntry } from './navigation'
import { navigationEntries, pageKey } from './navigation'

function contentPath(entry: Pick<NavigationEntry, 'section' | 'slug'>) {
  return `${pageKey(entry.section, entry.slug)}/page.mdx`
}

function pagePath(entry: Pick<NavigationEntry, 'section' | 'slug'>) {
  return `/${pageKey(entry.section, entry.slug)}`
}

function markdownPath(entry: Pick<NavigationEntry, 'section' | 'slug'>) {
  return `${pagePath(entry)}.md`
}

const siteFiles = ['/llms.txt', '/llms-full.txt', '/search-index.json'] as const

const knownPaths: ReadonlySet<string> = new Set([
  '/',
  ...siteFiles,
  ...navigationEntries.flatMap((entry) => [pagePath(entry), markdownPath(entry)]),
])

function isKnownInternalHref(href: string) {
  const [pathname = ''] = href.split('#')
  return knownPaths.has(pathname)
}

function markdownHref(href: string) {
  const [pathname = '', hash] = href.split('#')
  if (pathname === '/' || !knownPaths.has(pathname) || /\.[a-z]+$/.test(pathname)) return href
  return `${pathname}.md${hash === undefined ? '' : `#${hash}`}`
}

function prerenderPaths() {
  return Array.from(knownPaths)
}

export { contentPath, isKnownInternalHref, markdownHref, markdownPath, pagePath, prerenderPaths }
