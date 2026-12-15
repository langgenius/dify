import type { NavigationEntry } from './navigation'
import {
  defaultEntry,
  findNavigationEntry,
  findSectionFirstEntry,
  navigationEntries,
  pageKey,
} from './navigation'
import { contentPath } from './paths'

type DocLocation = {
  to: '/$section/$slug'
  params: Pick<NavigationEntry, 'section' | 'slug'>
  hash: string | undefined
}

const githubTree = 'https://github.com/langgenius/dify/tree/main/packages/dify-ui'

const githubContent = 'https://github.com/langgenius/dify/blob/main/packages/dify-ui-docs/content'

const npmPackage = 'https://www.npmjs.com/package/@langgenius/dify-ui'

function npmVersionUrl(version: string) {
  return `${npmPackage}/v/${encodeURIComponent(version)}`
}

const packageVersion: string =
  typeof import.meta.env !== 'undefined' && typeof import.meta.env.VITE_DIFY_UI_VERSION === 'string'
    ? import.meta.env.VITE_DIFY_UI_VERSION
    : ''

function isExternalHref(href: string) {
  return /^(?:https?:)?\/\//i.test(href)
}

function resolveDocHref(href: string): DocLocation | null {
  if (!href.startsWith('/')) return null
  const [pathname = '', hash] = href.split('#')
  if (pathname === '/') return { ...entryLocation(defaultEntry), hash }
  const sectionMatch = /^\/([a-z\d-]+)\/?$/.exec(pathname)
  if (sectionMatch?.[1]) {
    const first = findSectionFirstEntry(sectionMatch[1])
    return first ? { ...entryLocation(first), hash } : null
  }
  const match = /^\/([a-z\d-]+)\/([a-z\d-]+)\/?$/.exec(pathname)
  const section = match?.[1]
  const slug = match?.[2]
  const entry = section && slug ? findNavigationEntry(section, slug) : undefined
  if (!entry) return null
  return { ...entryLocation(entry), hash }
}

function entryLocation(entry: Pick<NavigationEntry, 'section' | 'slug'>) {
  return { to: '/$section/$slug', params: { section: entry.section, slug: entry.slug } } as const
}

function adjacentEntries(entry: Pick<NavigationEntry, 'section' | 'slug'>) {
  const index = navigationEntries.findIndex(
    (candidate) =>
      pageKey(candidate.section, candidate.slug) === pageKey(entry.section, entry.slug),
  )
  return {
    previous: index > 0 ? navigationEntries[index - 1] : undefined,
    next: index === -1 ? undefined : navigationEntries[index + 1],
  }
}

function editUrl(entry: Pick<NavigationEntry, 'section' | 'slug'>) {
  return `${githubContent}/${contentPath(entry)}`
}

export {
  adjacentEntries,
  editUrl,
  entryLocation,
  githubTree,
  isExternalHref,
  npmPackage,
  npmVersionUrl,
  packageVersion,
  resolveDocHref,
}
