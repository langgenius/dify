import { isNumber } from 'es-toolkit/predicate'
import { createLocalStorageItem } from '@/utils/storage'

export const COUNT_DOWN_TIME_MS = 59000
export const COUNT_DOWN_KEY = 'leftTime'

/** Milliseconds until the code can be sent again. `0` once the countdown has ended. */
export const countdownLeftTimeStorage = createLocalStorageItem(COUNT_DOWN_KEY, {
  is: isNumber,
  defaultValue: COUNT_DOWN_TIME_MS,
})
