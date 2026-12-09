'use client'

import { GoogleAnalyticsTagScripts, GoogleConsentDefaults } from '@/app/components/base/ga'
import { useSelectedLayoutSegments } from '@/next/navigation'
import Script from '@/next/script'
import { AnalyticsDisabled } from './analytics-disabled'
import { ConsoleAnalyticsRuntime } from './console-analytics-runtime'
import { WebAppAnalyticsRuntime } from './web-app-analytics-runtime'

type CloudAnalyticsLayoutBoundaryProps = {
  cookieYesSiteKey: string
  nonce?: string
  webAppOnly?: boolean
}

export function CloudAnalyticsLayoutBoundary({
  cookieYesSiteKey,
  nonce,
  webAppOnly = false,
}: CloudAnalyticsLayoutBoundaryProps) {
  const layoutSegments = useSelectedLayoutSegments()
  const cookieYesScript = (
    <Script
      id="cookieyes"
      strategy="beforeInteractive"
      type="text/javascript"
      src={`https://cdn-cookieyes.com/client_data/${cookieYesSiteKey}/script.js`}
      nonce={nonce}
    />
  )

  if (layoutSegments.includes('(webapp)') || layoutSegments.includes('(end-user)')) {
    return (
      <>
        {cookieYesScript}
        <WebAppAnalyticsRuntime />
      </>
    )
  }

  if (webAppOnly) return <AnalyticsDisabled />

  return (
    <>
      <GoogleConsentDefaults nonce={nonce} />
      {cookieYesScript}
      <GoogleAnalyticsTagScripts nonce={nonce} />
      <ConsoleAnalyticsRuntime />
    </>
  )
}
