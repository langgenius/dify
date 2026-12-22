'use client'

import type { ReactNode } from 'react'
import type { AppRouterInstance } from '@/next/navigation-context'
import { createElement } from 'react'
import { StandaloneRouterContext } from '@/next/navigation-context'
/**
 * Public client surface for the standalone Marketplace host (dify-marketplace).
 * Import this module instead of treating private Marketplace paths as Knip entries.
 */
import MarketplaceLiveSearch from '../home/marketplace-live-search'
import {
  MarketplaceSearchAutocomplete,
  MarketplaceSearchForm,
} from '../home/marketplace-search-autocomplete'

function StandaloneRouterProvider({
  router,
  children,
}: {
  router: Partial<AppRouterInstance>
  children: ReactNode
}) {
  return createElement(StandaloneRouterContext, { value: router }, children)
}

export const standaloneMarketplaceClient = {
  MarketplaceLiveSearch,
  MarketplaceSearchAutocomplete,
  MarketplaceSearchForm,
  StandaloneRouterProvider,
}
