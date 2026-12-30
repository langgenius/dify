import { isString } from 'es-toolkit/predicate'
import { createSessionStorageItem, createStrictSessionStorageTextItem } from '@/utils/storage'

export const REGISTRATION_SUCCESS_STORAGE_KEY = 'pending_registration_success_event'
/** The query of the landing URL of an account that OAuth created, until it is reported. */
export const OAUTH_REGISTRATION_SIGNAL_KEY = 'oauth_registration_signal'
const FLUSH_RETRY_DELAYS_MS = [1000, 4000, 16000] as const

export const REGISTRATION_METHODS = ['email', 'oauth'] as const

export const ATTRIBUTION_KEYS = [
  'utm_source',
  'utm_medium',
  'utm_campaign',
  'utm_content',
  'utm_term',
  'slug',
] as const

export type RegistrationMethod = (typeof REGISTRATION_METHODS)[number]
export type RegistrationEntryMode = 'console' | 'end_user'
export type RegistrationAttribution = Partial<Record<(typeof ATTRIBUTION_KEYS)[number], string>>

export type RegistrationIntent = {
  registrationId: string
  occurredAt: number
  method: RegistrationMethod
  entryMode?: RegistrationEntryMode
  attribution: RegistrationAttribution
}

let registrationDeliveryGeneration = 0
let flushRetryTimer: ReturnType<typeof setTimeout> | null = null
let flushRetryAttempt = 0

const registrationMarkerStorage = createStrictSessionStorageTextItem(
  REGISTRATION_SUCCESS_STORAGE_KEY,
)
const oauthRegistrationSignalStorage = createSessionStorageItem(OAUTH_REGISTRATION_SIGNAL_KEY, {
  format: 'text',
  is: isString,
})

export const readStoredRegistrationMarker = () => registrationMarkerStorage.get()

export const writeStoredRegistrationMarker = (value: string) => registrationMarkerStorage.set(value)

export const removeStoredRegistrationMarker = () => registrationMarkerStorage.reset()

export const storeOAuthRegistrationSignal = (landingQuery: string) => {
  if (typeof window !== 'undefined') oauthRegistrationSignalStorage.set(landingQuery)
}

export const clearOAuthRegistrationSignal = () => {
  if (typeof window !== 'undefined') oauthRegistrationSignalStorage.reset()
}

export const readOAuthRegistrationSignal = () => oauthRegistrationSignalStorage.get()

export const getRegistrationDeliveryGeneration = () => registrationDeliveryGeneration

export const clearRegistrationFlushRetry = () => {
  if (flushRetryTimer !== null) {
    clearTimeout(flushRetryTimer)
    flushRetryTimer = null
  }
  flushRetryAttempt = 0
}

export const scheduleRegistrationFlushRetry = (runFlush: () => void) => {
  if (flushRetryAttempt >= FLUSH_RETRY_DELAYS_MS.length) return

  const delay = FLUSH_RETRY_DELAYS_MS[flushRetryAttempt]
  flushRetryAttempt += 1
  const generation = registrationDeliveryGeneration
  if (flushRetryTimer !== null) clearTimeout(flushRetryTimer)

  flushRetryTimer = setTimeout(() => {
    flushRetryTimer = null
    if (generation !== registrationDeliveryGeneration) return
    runFlush()
  }, delay)
}

export const invalidateRegistrationDeliveryState = () => {
  registrationDeliveryGeneration += 1
  clearRegistrationFlushRetry()
  removeStoredRegistrationMarker()
}

export const discardRegistrationSessionState = () => {
  invalidateRegistrationDeliveryState()
  clearOAuthRegistrationSignal()
}
