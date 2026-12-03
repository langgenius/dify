import type { NavigationEntry, SectionId } from './navigation'
import { defaultEntry, navigationEntries, pageKey, sectionFirstEntries } from './navigation'

function contentPath(entry: Pick<NavigationEntry, 'section' | 'slug'>) {
  return `${pageKey(entry.section, entry.slug)}/page.mdx`
}

function sectionPath(section: SectionId) {
  return `/${section}`
}

function pagePath(entry: Pick<NavigationEntry, 'section' | 'slug'>) {
  return `/${pageKey(entry.section, entry.slug)}`
}

function markdownPath(entry: Pick<NavigationEntry, 'section' | 'slug'>) {
  return `${pagePath(entry)}.md`
}

const siteFiles = ['/llms.txt', '/llms-full.txt', '/search-index.json'] as const

const redirectTargets: ReadonlyMap<string, NavigationEntry> = new Map([
  ['/', defaultEntry],
  ...sectionFirstEntries.map((entry): [string, NavigationEntry] => [
    sectionPath(entry.section),
    entry,
  ]),
])

const knownPaths: ReadonlySet<string> = new Set([
  ...redirectTargets.keys(),
  ...siteFiles,
  ...navigationEntries.flatMap((entry) => [pagePath(entry), markdownPath(entry)]),
])

function isKnownInternalHref(href: string) {
  const [pathname = ''] = href.split('#')
  return knownPaths.has(pathname)
}

function markdownHref(href: string) {
  const [pathname = '', hash] = href.split('#')
  const suffix = hash === undefined ? '' : `#${hash}`
  const redirectTarget = redirectTargets.get(pathname)
  if (redirectTarget) return `${markdownPath(redirectTarget)}${suffix}`
  if (!knownPaths.has(pathname) || /\.[a-z]+$/.test(pathname)) return href
  return `${pathname}.md${suffix}`
}

function prerenderPaths() {
  return Array.from(knownPaths)
}

export {
  contentPath,
  isKnownInternalHref,
  markdownHref,
  markdownPath,
  pagePath,
  prerenderPaths,
  sectionPath,
}
