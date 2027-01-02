import { isBoolean } from 'es-toolkit/predicate'
import { createLocalStorageItem } from '@/utils/storage'

export const newKnowledgeGuideDismissedStorage = createLocalStorageItem(
  'dify-new-knowledge-guide-dismissed',
  { is: isBoolean, defaultValue: false },
)
