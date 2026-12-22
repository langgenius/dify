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

type Navigation = ReturnType<typeof createNavigation>

function createRedirectTargets({
  defaultEntry,
  sectionFirstEntries,
}: Pick<Navigation, 'defaultEntry' | 'sectionFirstEntries'>): ReadonlyMap<string, NavigationEntry> {
  return new Map([
    ['/', defaultEntry],
    ...sectionFirstEntries.map((entry): [string, NavigationEntry] => [
      sectionPath(entry.section),
      entry,
    ]),
  ])
}

function renderRedirects(navigation: Pick<Navigation, 'defaultEntry' | 'sectionFirstEntries'>) {
  return Array.from(createRedirectTargets(navigation), ([from, entry]) =>
    (from === '/' ? [from] : [from, `${from}/`])
      .map((source) => `${source} ${pagePath(entry)} 302\n`)
      .join(''),
  ).join('')
}

function createPaths(
  navigation: Pick<Navigation, 'defaultEntry' | 'navigationEntries' | 'sectionFirstEntries'>,
) {
  const redirectTargets = createRedirectTargets(navigation)
  const pagePaths = [
    ...siteFiles,
    ...navigation.navigationEntries.flatMap((entry) => [pagePath(entry), markdownPath(entry)]),
  ]
  const knownPaths: ReadonlySet<string> = new Set([...redirectTargets.keys(), ...pagePaths])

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
    return pagePaths
  }

  return { isKnownInternalHref, markdownHref, prerenderPaths }
}
export { contentPath, createPaths, markdownPath, pagePath, renderRedirects, sectionPath }
