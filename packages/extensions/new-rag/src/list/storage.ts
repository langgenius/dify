import { createLocalStorageItem } from '@dify/web-sdk/utils'
import { isBoolean } from 'es-toolkit/predicate'

export const newKnowledgeGuideDismissedStorage = createLocalStorageItem(
  'dify-new-knowledge-guide-dismissed',
  { is: isBoolean, defaultValue: false },
)
