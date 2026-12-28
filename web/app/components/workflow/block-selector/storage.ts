import { isBoolean } from 'es-toolkit/predicate'
import { createLocalStorageItem } from '@/utils/storage'

export const featuredToolsCollapsedStorage = createLocalStorageItem(
  'workflow_tools_featured_collapsed',
  { is: isBoolean, defaultValue: false },
)

export const featuredTriggersCollapsedStorage = createLocalStorageItem(
  'workflow_triggers_featured_collapsed',
  { is: isBoolean, defaultValue: false },
)

export const ragRecommendationsCollapsedStorage = createLocalStorageItem(
  'workflow_rag_recommendations_collapsed',
  { is: isBoolean, defaultValue: false },
)
