import Cookies from 'js-cookie'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { flushRegistrationSuccess } from '@/app/components/base/amplitude/registration-tracking'
import { flushEvents } from '@/app/components/base/amplitude/utils'
import {
  OAUTH_NEW_USER_PARAM,
  reportOAuthRegistrationIfNewUser,
} from '@/app/components/oauth-registration-attribution'
import { toast } from '@/app/notifications'
import { getErrorMessage } from '@/utils/error-message'

const ANALYTICS_FLUSH_TIMEOUT_MS = 500

function settleBestEffort(fn: () => PromiseLike<unknown> | undefined): Promise<void> {
  try {
    return Promise.resolve(fn()).then(
      () => undefined,
      () => undefined,
    )
  } catch {
    return Promise.resolve()
  }
}

async function flushAnalyticsBestEffort() {
  let timerId: ReturnType<typeof setTimeout> | undefined
  try {
    await Promise.race([
      Promise.all([
        settleBestEffort(() => flushRegistrationSuccess()),
        settleBestEffort(() => flushEvents()?.promise),
      ]),
      new Promise<void>((resolve) => {
        timerId = globalThis.setTimeout(resolve, ANALYTICS_FLUSH_TIMEOUT_MS)
      }),
    ])
  } finally {
    if (timerId !== undefined) globalThis.clearTimeout(timerId)
  }
}

/** Leaves out the new-account marker, which must not count the account that signs in next. */
export function buildReturnUrl(pathname: string, searchParams: URLSearchParams) {
  const params = new URLSearchParams(searchParams)
  params.delete(OAUTH_NEW_USER_PARAM)
  const search = `?${params.toString()}`
  try {
    return `${globalThis.location.origin}${pathname}${search}`
  } catch {
    return pathname + search
  }
}

export function buildOAuthCallbackUrl(redirectUri: string, code: string, state: string | null) {
  const url = new URL(redirectUri)
  url.searchParams.set('code', code)
  if (state) url.searchParams.set('state', state)
  return url.toString()
}

type SilentAuthorizeOptions = {
  authAppInfo: { auto_authorize: boolean } | undefined
  authorize: (input: { body: { client_id: string } }) => Promise<{ code: string }>
  clientId: string
  hasOAuthParams: boolean
  isLoggedIn: boolean
  isProfileLoading: boolean
  redirectUri: string
  searchParams: URLSearchParams
  state: string | null
}

/**
 * Skips the consent screen for first-party apps (e.g. the Dify Marketplace)
 * flagged with `auto_authorize` on their `oauth_provider_apps` row, as
 * returned by `POST /oauth/provider`. The flag is only a rendering hint:
 * issuing an authorization code still requires a logged-in console session,
 * so a tampered response only affects the tamperer's own UI.
 */
export function useSilentAuthorize({
  authAppInfo,
  authorize,
  clientId,
  hasOAuthParams,
  isLoggedIn,
  isProfileLoading,
  redirectUri,
  searchParams,
  state,
}: SilentAuthorizeOptions) {
  const { t } = useTranslation(['oauth'])
  const navigate = useNavigate()
  const startedRef = useRef(false)
  const [autoAuthorizationFailed, setAutoAuthorizationFailed] = useState(false)
  const shouldAutoAuthorize = hasOAuthParams && Boolean(authAppInfo?.auto_authorize)

  useEffect(() => {
    if (!shouldAutoAuthorize || startedRef.current || isProfileLoading) return

    if (!isLoggedIn) {
      startedRef.current = true
      const returnUrl = buildReturnUrl('/account/oauth/authorize', searchParams)
      void navigate(`/signin?redirect_url=${encodeURIComponent(returnUrl)}`, { replace: true })
      return
    }

    startedRef.current = true
    const authorizeSearchParams = new URLSearchParams(searchParams)
    const persistedNewUser = reportOAuthRegistrationIfNewUser(authorizeSearchParams)
    if (persistedNewUser) Cookies.remove('utm_info')

    void authorize({ body: { client_id: clientId } })
      .then(async ({ code }) => {
        await flushAnalyticsBestEffort()
        globalThis.location.href = buildOAuthCallbackUrl(redirectUri, code, state)
      })
      .catch((error: unknown) => {
        setAutoAuthorizationFailed(true)
        const message = getErrorMessage(error) ?? String(error)
        toast.error(`${t(($) => $['error.authorizeFailed'], { ns: 'oauth' })}: ${message}`)
      })
  }, [
    authorize,
    clientId,
    isLoggedIn,
    isProfileLoading,
    redirectUri,
    navigate,
    searchParams,
    shouldAutoAuthorize,
    state,
    t,
  ])

  return {
    isAutoAuthorizing: shouldAutoAuthorize && !autoAuthorizationFailed,
  }
}
