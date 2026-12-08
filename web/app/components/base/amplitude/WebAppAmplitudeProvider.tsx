'use client'

import type { WebAppEventTracker } from './web-app-event'
import { useEffect } from 'react'
import { useAnalyticsConsent } from '@/app/components/base/analytics-consent/consent-store'
import { getQueryClient } from '@/app/get-query-client'
import { webAppQuery } from '@/service/webapp'
import { captureWebAppAuthSession, getWebAppAuthSessionSnapshot } from '@/service/webapp-auth'
import { sendWebAppAmplitudeEvent, setWebAppAmplitudeOptOut } from './web-app-client'
import { registerWebAppEventTracker } from './web-app-event'

const trackConsentedEvent: WebAppEventTracker = async (eventName, properties) => {
  if (eventName === 'webapp_run') return sendWebAppAmplitudeEvent(eventName, properties)

  try {
    const isCurrentSession = captureWebAppAuthSession()
    const profile = await getQueryClient().query(
      webAppQuery.account.profile.get.queryOptions({
        context: { authSession: getWebAppAuthSessionSnapshot() },
        meta: { errorToast: false },
        retry: false,
      }),
    )
    if (profile.id && isCurrentSession())
      await sendWebAppAmplitudeEvent(eventName, properties, profile.id)
  } catch {
    // An unavailable account must not delay or interrupt the user's action.
  }
}

export function WebAppAmplitudeProvider() {
  const consent = useAnalyticsConsent()

  useEffect(() => {
    if (consent !== 'granted') {
      setWebAppAmplitudeOptOut(true)
      return
    }

    setWebAppAmplitudeOptOut(false)
    const unregisterTracker = registerWebAppEventTracker(trackConsentedEvent)

    return () => {
      unregisterTracker()
      setWebAppAmplitudeOptOut(true)
    }
  }, [consent])

  return null
}
