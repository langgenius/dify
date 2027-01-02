import { createLocalStorageItem, isOneOf } from '@/utils/storage'

/** `index.html` reads this before the app starts, to know whether it may show the Dify mark. */
export const startupMarkStorage = createLocalStorageItem('startup-mark', {
  is: isOneOf('dify', 'none'),
  format: 'text',
})
