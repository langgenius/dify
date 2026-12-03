type DocPage = {
  slug: string
  title: string
}

type DocSection<Id extends string = string> = {
  id: Id
  title: string
  pages: readonly DocPage[]
}

const navigation = [
  {
    id: 'get-started',
    title: 'Get started',
    pages: [
      { slug: 'overview', title: 'Overview' },
      { slug: 'installation', title: 'Installation' },
    ],
  },
  { id: 'foundations', title: 'Foundations', pages: [] },
  { id: 'guides', title: 'Guides', pages: [] },
  {
    id: 'components',
    title: 'Components',
    pages: [
      { slug: 'button', title: 'Button' },
      { slug: 'dialog', title: 'Dialog' },
      { slug: 'select', title: 'Select' },
    ],
  },
  { id: 'utilities', title: 'Utilities', pages: [] },
] as const satisfies readonly DocSection[]

type SectionId = (typeof navigation)[number]['id']

type NavigationEntry = DocPage & {
  section: SectionId
  sectionTitle: string
}

const sectionIds: ReadonlySet<string> = new Set(navigation.map((section) => section.id))

function isSectionId(value: string): value is SectionId {
  return sectionIds.has(value)
}

const navigationEntries: readonly NavigationEntry[] = navigation.flatMap((section) =>
  section.pages.map((page) => ({ ...page, section: section.id, sectionTitle: section.title })),
)

function pageKey(section: string, slug: string) {
  return `${section}/${slug}`
}

function findNavigationEntry(section: string, slug: string) {
  return navigationEntries.find((entry) => entry.section === section && entry.slug === slug)
}

export { findNavigationEntry, isSectionId, navigation, navigationEntries, pageKey }

export type { NavigationEntry }
