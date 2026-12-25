import type { RouteHandle } from '@/app/route-handle'
import { useLocation, useMatches } from 'react-router'
import { GoogleAnalyticsTagScripts, GoogleConsentDefaults } from '@/app/components/base/ga'
import { Script } from '@/app/components/base/script'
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
  const routeGroup = useMatches()
    .map(({ handle }) => (handle as RouteHandle | undefined)?.routeGroup)
    .find((group) => group !== undefined)
  const [route, childRoute] = useLocation().pathname.split('/').filter(Boolean)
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
