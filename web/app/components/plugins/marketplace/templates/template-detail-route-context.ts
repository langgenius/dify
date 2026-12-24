import type { MarketplaceTemplate } from '@dify/contracts/marketplace'
import { createContext, use } from 'react'

export type TemplateDetailRouteValue = {
  open: (template: MarketplaceTemplate) => void
}

export const TemplateDetailRouteContext = createContext<TemplateDetailRouteValue | null>(null)

export function useOptionalTemplateDetailRoute() {
  return use(TemplateDetailRouteContext)
}

export function useTemplateDetailRoute() {
  const route = use(TemplateDetailRouteContext)
  if (!route)
    throw new Error('useTemplateDetailRoute must be used within TemplateDetailRouteProvider')
  return route
}
