import { isBoolean } from 'es-toolkit/predicate'
import { createLocalStorageItem } from '@/utils/storage'

export const MULTIMODAL_RETRIEVAL_GUIDANCE_DISMISSED_STORAGE_KEY =
  'dify-knowledge-multimodal-retrieval-embedding-guidance-dismissed'

export const multimodalRetrievalGuidanceDismissedStorage = createLocalStorageItem(
  MULTIMODAL_RETRIEVAL_GUIDANCE_DISMISSED_STORAGE_KEY,
  { is: isBoolean, defaultValue: false },
)
