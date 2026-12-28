import { isBoolean } from 'es-toolkit/predicate'
import { createLocalStorageItem } from '@/utils/storage'

export const inlineLabelHintDismissedStorage = createLocalStorageItem(
  'question-classifier-inline-label-hint-dismissed',
  { is: isBoolean, defaultValue: false },
)
