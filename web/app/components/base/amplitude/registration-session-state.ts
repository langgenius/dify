export const REGISTRATION_SUCCESS_STORAGE_KEY = 'pending_registration_success_event'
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

export const getRegistrationSessionStorage = (): Storage | null => {
  try {
    if (typeof window === 'undefined') return null
    return window.sessionStorage
  } catch {
    return null
  }
}

export const removeStoredRegistrationMarker = (storage = getRegistrationSessionStorage()) => {
  try {
    storage?.removeItem(REGISTRATION_SUCCESS_STORAGE_KEY)
  } catch {}
}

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

export const discardRegistrationSessionState = () => {
  registrationDeliveryGeneration += 1
  clearRegistrationFlushRetry()
  removeStoredRegistrationMarker()
}
