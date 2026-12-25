import type { RegistrationEntryMode } from './base/amplitude/registration-session-state'
import Cookies from 'js-cookie'
import { isEndUserSignIn } from '@/app/routes/auth/signin/utils/end-user-login'
import { sendGAEvent } from '@/utils/gtag'
import {
  ATTRIBUTION_KEYS,
  clearOAuthRegistrationSignal,
  readOAuthRegistrationSignal,
} from './base/amplitude/registration-session-state'
import {
  normalizeRegistrationAttribution,
  rememberRegistrationSuccess,
} from './base/amplitude/registration-tracking'

type SearchParamReader = {
  get: (name: string) => string | null
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value)

const readSearchParamAttribution = (searchParams: SearchParamReader) => {
  const attribution: Record<string, string> = {}
  ATTRIBUTION_KEYS.forEach((key) => {
    const value = searchParams.get(key)?.trim()
    if (value) attribution[key] = value
  })
  return attribution
}

const parseCookieUtmInfo = (raw: string | undefined) => {
  if (!raw) return {} as Record<string, unknown>

  try {
    const parsed: unknown = JSON.parse(raw)
    return isRecord(parsed) ? parsed : {}
  } catch (e) {
    console.error('Failed to parse utm_info cookie:', e)
    return {} as Record<string, unknown>
  }
}

const readOAuthRegistrationAttribution = ({
  cookieValue,
  searchParams,
}: {
  cookieValue?: string
  searchParams: SearchParamReader
}) => {
  const merged = {
    ...parseCookieUtmInfo(cookieValue),
    ...readSearchParamAttribution(searchParams),
  }
  return normalizeRegistrationAttribution(Object.keys(merged).length ? merged : null)
}

/**
 * Reports the account that an OAuth sign-in of this kind has just created, if it created one.
 * Returns whether the registration was stored for Amplitude, which waits for consent and an
 * identity.
 */
export const reportOAuthRegistration = (entryMode: RegistrationEntryMode) => {
  const landingQuery = readOAuthRegistrationSignal()
  if (landingQuery === null) return false
  const searchParams = new URLSearchParams(landingQuery)
  if (isEndUserSignIn(searchParams) !== (entryMode === 'end_user')) return false
  clearOAuthRegistrationSignal()

  const utmInfo = readOAuthRegistrationAttribution({
    cookieValue: Cookies.get('utm_info'),
    searchParams,
  })
  Cookies.remove('utm_info')
  sendGAEvent(utmInfo ? 'user_registration_success_with_utm' : 'user_registration_success', {
    method: 'oauth',
    ...utmInfo,
    entry_mode: entryMode,
  })
  return rememberRegistrationSuccess({
    method: 'oauth',
    utmInfo,
    ...(entryMode === 'end_user' && { entryMode }),
  })
}
