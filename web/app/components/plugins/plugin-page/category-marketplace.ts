import type { PluginCategoryEnum } from '../types'

export type EmbeddedMarketplaceCategory = 'agent-strategy' | 'extension' | 'trigger'

/** The categories whose installed plugins have a page of their own. */
export type PluginPageCategory = EmbeddedMarketplaceCategory | typeof PluginCategoryEnum.tool

export const getCategoryMarketplaceId = (category: EmbeddedMarketplaceCategory) =>
  `plugin-category-marketplace-${category}`
