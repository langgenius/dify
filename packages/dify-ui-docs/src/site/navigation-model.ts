import type { LoaderOutput } from 'fumadocs-core/source'

type NavigationEntry = {
  section: string
  sectionTitle: string
  slug: string
  title: string
}

type NavigationSection = {
  id: string
  title: string
  pages: NavigationEntry[]
}

function createNavigation(source: Pick<LoaderOutput, 'getPageTree' | 'getPages'>) {
  const pagesByUrl = new Map(source.getPages().map((page) => [page.url, page]))
  const navigation: NavigationSection[] = source.getPageTree().children.flatMap((section) => {
    if (section.type !== 'folder' || typeof section.name !== 'string') return []
    const title = section.name
    const pages = section.children.flatMap((node) => {
      if (node.type !== 'page') return []
      const page = pagesByUrl.get(node.url)
      const [section, slug] = page?.slugs ?? []
      if (!section || !slug || page?.slugs.length !== 2 || !page.data.title) return []
      return [{ section, sectionTitle: title, slug, title: page.data.title }]
    })
    const first = pages[0]
    return first ? [{ id: first.section, title, pages }] : []
  })
  const navigationEntries = navigation.flatMap((section) => section.pages)
  const sectionFirstEntries = navigation.flatMap((section) => section.pages.slice(0, 1))
  const defaultEntry = navigationEntries[0]
  if (!defaultEntry) throw new Error('The documentation page tree must contain at least one page')
  const findNavigationEntry = (section: string, slug: string) =>
    navigationEntries.find((entry) => entry.section === section && entry.slug === slug)
  const findSectionFirstEntry = (section: string) =>
    sectionFirstEntries.find((entry) => entry.section === section)

  return {
    navigation,
    navigationEntries,
    sectionFirstEntries,
    defaultEntry,
    findNavigationEntry,
    findSectionFirstEntry,
  }
}

function pageKey(section: string, slug: string) {
  return `${section}/${slug}`
}

export { createNavigation, pageKey }
export type { NavigationEntry }
