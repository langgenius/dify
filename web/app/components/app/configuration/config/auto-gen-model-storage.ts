import type { Model } from '@/types/app'
import { isPlainObject } from 'es-toolkit/predicate'
import { createLocalStorageItem } from '@/utils/storage'

// `mode` is not checked: model selection stores none when the provider reports none.
export const isStoredModel = (stored: unknown): stored is Model =>
  isPlainObject(stored) &&
  typeof stored.provider === 'string' &&
  typeof stored.name === 'string' &&
  isPlainObject(stored.completion_params)

export const autoGenModelStorage = createLocalStorageItem('auto-gen-model', { is: isStoredModel })
