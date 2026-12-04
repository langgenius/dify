import { source } from '../collections/source'
import { createNavigation } from './navigation-model'

const { navigation, navigationEntries, defaultEntry, findNavigationEntry, findSectionFirstEntry } =
  createNavigation(source)

export { defaultEntry, findNavigationEntry, findSectionFirstEntry, navigation, navigationEntries }
export { pageKey } from './navigation-model'
export type { NavigationEntry } from './navigation-model'
