'use client'

import { GoogleAnalyticsTagScripts, GoogleConsentDefaults } from '@/app/components/base/ga'
import { useSelectedLayoutSegments } from '@/next/navigation'
import Script from '@/next/script'
import { AnalyticsDisabled } from './analytics-disabled'
import { ConsoleAnalyticsRuntime } from './console-analytics-runtime'
import { WebAppAnalyticsRuntime } from './web-app-analytics-runtime'

const PUBLISHED_WEB_APP_ROUTES = ['agent', 'chat', 'completion', 'workflow']

type CloudAnalyticsLayoutBoundaryProps = {
  cookieYesSiteKey: string
  nonce?: string
  webAppOnly?: boolean
  isEmbedded?: boolean
}

export function CloudAnalyticsLayoutBoundary({
  cookieYesSiteKey,
  nonce,
  webAppOnly = false,
  isEmbedded = false,
}: CloudAnalyticsLayoutBoundaryProps) {
  const [routeGroup, route, childRoute] = useSelectedLayoutSegments()
  const isWebApp = routeGroup === '(webapp)'
  const isConsumer = isWebApp || routeGroup === '(end-user)'
  const isTrackedWebApp =
    PUBLISHED_WEB_APP_ROUTES.some((publishedRoute) => publishedRoute === route) ||
    (route === 'environment' && (childRoute === 'chat' || childRoute === 'workflow'))

  if (isConsumer && (isEmbedded || (isWebApp && !isTrackedWebApp))) return <AnalyticsDisabled />
  if (!isConsumer && webAppOnly) return <AnalyticsDisabled />

  const cookieYesScript = (
    <Script
      id="cookieyes"
      strategy={isConsumer ? 'afterInteractive' : 'beforeInteractive'}
      type="text/javascript"
      src={`https://cdn-cookieyes.com/client_data/${cookieYesSiteKey}/script.js`}
      nonce={nonce}
    />
  )

  if (isConsumer) {
    return (
      <>
        {cookieYesScript}
        <WebAppAnalyticsRuntime />
      </>
    )
  }

  return (
    <>
      <GoogleConsentDefaults nonce={nonce} />
      {cookieYesScript}
      <GoogleAnalyticsTagScripts nonce={nonce} />
      <ConsoleAnalyticsRuntime />
    </>
  )
}
