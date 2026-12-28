import { isBoolean, isNumber } from 'es-toolkit/predicate'
import { createLocalStorageItem } from '@/utils/storage'

export const LEARN_DIFY_HIDDEN_STORAGE_KEY = 'explore-learn-dify-hidden'

export const learnDifyHiddenStorage = createLocalStorageItem(LEARN_DIFY_HIDDEN_STORAGE_KEY, {
  is: isBoolean,
  defaultValue: false,
})

export const LEARN_DIFY_COUNT_STORAGE_KEY = 'explore-learn-dify-count'

/** How many lessons the last visit had, to keep their place before they load. */
export const learnDifyCountStorage = createLocalStorageItem(LEARN_DIFY_COUNT_STORAGE_KEY, {
  is: isNumber,
  defaultValue: 0,
})
