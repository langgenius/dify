import type { createNavigation, NavigationEntry } from './navigation-model'
import { pageKey } from './navigation-model'

function contentPath(entry: Pick<NavigationEntry, 'section' | 'slug'>) {
  return `${pageKey(entry.section, entry.slug)}/index.mdx`
}

function sectionPath(section: string) {
  return `/${section}`
}

function pagePath(entry: Pick<NavigationEntry, 'section' | 'slug'>) {
  return `/${pageKey(entry.section, entry.slug)}`
}

function markdownPath(entry: Pick<NavigationEntry, 'section' | 'slug'>) {
  return `${pagePath(entry)}.md`
}

const siteFiles = ['/llms.txt', '/llms-full.txt', '/search-index.json'] as const

function createPaths({
  defaultEntry,
  navigationEntries,
  sectionFirstEntries,
}: Pick<
  ReturnType<typeof createNavigation>,
  'defaultEntry' | 'navigationEntries' | 'sectionFirstEntries'
>) {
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

  return { isKnownInternalHref, markdownHref, prerenderPaths }
}
export { contentPath, createPaths, markdownPath, pagePath, sectionPath }
