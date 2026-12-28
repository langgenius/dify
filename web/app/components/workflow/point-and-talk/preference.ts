import { isString } from 'es-toolkit/predicate'
import { createLocalStorageItem } from '@/utils/storage'

// Providers define their own effort levels, including values beyond low/medium/high.
export const effortStorage = createLocalStorageItem('dify-point-and-talk-reasoning-effort', {
  is: isString,
  defaultValue: 'low',
})
