'use client'

import type { ReactNode } from 'react'
import type { PluginPageSelection } from './context'
import type { FilterState } from './filter-management'
import { useState } from 'react'
import { ContextSelectorProvider } from '@/context/selector-provider'
import { PluginPageContext } from './context'

type PluginPageContextProviderProps = {
  children: ReactNode
  initialFilters?: FilterState
}

export const PluginPageContextProvider = ({
  children,
  initialFilters,
}: PluginPageContextProviderProps) => {
  const [filters, setFilters] = useState<FilterState>(
    initialFilters ?? {
      categories: [],
      tags: [],
      searchQuery: '',
    },
  )
  const [selectedItem, setSelectedItem] = useState<PluginPageSelection | undefined>()

  return (
    <ContextSelectorProvider
      context={PluginPageContext}
      value={{
        selectedItem,
        setSelectedItem,
        filters,
        setFilters,
      }}
    >
      {children}
    </ContextSelectorProvider>
  )
}
