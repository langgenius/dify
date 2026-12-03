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
  {
    id: 'foundations',
    title: 'Foundations',
    pages: [
      { slug: 'colors', title: 'Colors' },
      { slug: 'typography', title: 'Typography' },
      { slug: 'shadows', title: 'Shadows' },
      { slug: 'radius', title: 'Radius' },
    ],
  },
  {
    id: 'guides',
    title: 'Guides',
    pages: [
      { slug: 'accessible-names', title: 'Accessible names' },
      { slug: 'forms', title: 'Forms' },
      { slug: 'overlays', title: 'Overlays' },
      { slug: 'selection', title: 'Selection' },
      { slug: 'styling', title: 'Styling' },
    ],
  },
  {
    id: 'components',
    title: 'Components',
    pages: [
      { slug: 'alert', title: 'Alert' },
      { slug: 'alert-dialog', title: 'Alert Dialog' },
      { slug: 'autocomplete', title: 'Autocomplete' },
      { slug: 'avatar', title: 'Avatar' },
      { slug: 'breadcrumb', title: 'Breadcrumb' },
      { slug: 'button', title: 'Button' },
      { slug: 'checkbox', title: 'Checkbox' },
      { slug: 'checkbox-group', title: 'Checkbox Group' },
      { slug: 'coachmark', title: 'Coachmark' },
      { slug: 'collapsible', title: 'Collapsible' },
      { slug: 'combobox', title: 'Combobox' },
      { slug: 'context-menu', title: 'Context Menu' },
      { slug: 'date-picker', title: 'Date Picker' },
      { slug: 'date-time-picker', title: 'Date Time Picker' },
      { slug: 'dialog', title: 'Dialog' },
      { slug: 'direction-provider', title: 'Direction Provider' },
      { slug: 'drawer', title: 'Drawer' },
      { slug: 'field', title: 'Field' },
      { slug: 'fieldset', title: 'Fieldset' },
      { slug: 'file-drop', title: 'File Drop' },
      { slug: 'file-tree', title: 'File Tree' },
      { slug: 'form', title: 'Form' },
      { slug: 'icon-button', title: 'Icon Button' },
      { slug: 'infotip', title: 'Infotip' },
      { slug: 'input', title: 'Input' },
      { slug: 'input-group', title: 'Input Group' },
      { slug: 'kbd', title: 'Kbd' },
      { slug: 'menu', title: 'Menu' },
      { slug: 'meter', title: 'Meter' },
      { slug: 'number-field', title: 'Number Field' },
      { slug: 'pagination', title: 'Pagination' },
      { slug: 'password-field', title: 'Password Field' },
      { slug: 'popover', title: 'Popover' },
      { slug: 'preview-card', title: 'Preview Card' },
      { slug: 'progress', title: 'Progress' },
      { slug: 'radio-group', title: 'Radio Group' },
      { slug: 'scroll-area', title: 'Scroll Area' },
      { slug: 'segmented-control', title: 'Segmented Control' },
      { slug: 'select', title: 'Select' },
      { slug: 'separator', title: 'Separator' },
      { slug: 'slider', title: 'Slider' },
      { slug: 'spinner', title: 'Spinner' },
      { slug: 'status-dot', title: 'Status Dot' },
      { slug: 'switch', title: 'Switch' },
      { slug: 'tabs', title: 'Tabs' },
      { slug: 'textarea', title: 'Textarea' },
      { slug: 'time-picker', title: 'Time Picker' },
      { slug: 'toast', title: 'Toast' },
      { slug: 'toggle', title: 'Toggle' },
      { slug: 'tooltip', title: 'Tooltip' },
    ],
  },
  {
    id: 'utilities',
    title: 'Utilities',
    pages: [
      { slug: 'cn', title: 'cn' },
      { slug: 'merge-props', title: 'mergeProps' },
      { slug: 'use-media-query', title: 'useMediaQuery' },
      { slug: 'use-merged-refs', title: 'useMergedRefs' },
      { slug: 'use-ref-with-init', title: 'useRefWithInit' },
      { slug: 'use-render', title: 'useRender' },
    ],
  },
  {
    id: 'contributing',
    title: 'Contributing',
    pages: [
      { slug: 'authoring', title: 'Public API authoring' },
      { slug: 'testing', title: 'Testing and development' },
    ],
  },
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

function findSectionFirstEntry(section: string) {
  return navigationEntries.find((entry) => entry.section === section)
}

const sectionFirstEntries: readonly NavigationEntry[] = navigation.flatMap((section) => {
  const first = findSectionFirstEntry(section.id)
  return first ? [first] : []
})

const defaultEntry: NavigationEntry = (() => {
  const entry = findNavigationEntry('get-started', 'overview') ?? navigationEntries[0]
  if (!entry) throw new Error('Navigation must define at least one documentation page')
  return entry
})()

export {
  defaultEntry,
  findNavigationEntry,
  findSectionFirstEntry,
  isSectionId,
  navigation,
  navigationEntries,
  pageKey,
  sectionFirstEntries,
}

export type { NavigationEntry, SectionId }
