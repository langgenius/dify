import type { DebugWithSingleOrMultipleModelConfigs } from './types'
import { isPlainObject } from 'es-toolkit/predicate'
import { createLocalStorageItem } from '@/utils/storage'

// Only the outer record is checked. One unusable app must not discard the settings of the others.
const isDebugModelConfigs = (stored: unknown): stored is DebugWithSingleOrMultipleModelConfigs =>
  isPlainObject(stored)

export const debugModelConfigsStorage = createLocalStorageItem(
  'app-debug-with-single-or-multiple-models',
  { is: isDebugModelConfigs, defaultValue: {} },
)
