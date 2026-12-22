'use client'

import type { FilterState } from './filter-management'
import { noop } from 'es-toolkit/function'
import { createContext, useContextSelector } from 'use-context-selector'

export type PluginPageSelection =
  | { type: 'builtinTool'; id: string }
  | { type: 'plugin'; id: string }

type PluginPageContextValue = {
  selectedItem: PluginPageSelection | undefined
  setSelectedItem: (item?: PluginPageSelection) => void
  filters: FilterState
  setFilters: (filter: FilterState) => void
}

export const PluginPageContext = createContext<PluginPageContextValue>({
  selectedItem: undefined,
  setSelectedItem: noop,
  filters: {
    categories: [],
    tags: [],
    searchQuery: '',
  },
  setFilters: noop,
})

export function usePluginPageContext<T>(selector: (value: PluginPageContextValue) => T) {
  return useContextSelector(PluginPageContext, selector)
}
