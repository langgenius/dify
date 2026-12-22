import { useQuery } from '@tanstack/react-query'
import { COOKIEYES_SITE_KEY, IS_PROD, WEB_PREFIX, WEBAPP_COOKIEYES_SITE_KEY } from '@/config'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { isClient } from '@/utils/client'
import { getRuntimeCspNonce } from '@/utils/csp-nonce'
import { AnalyticsDisabled } from './analytics-disabled'
import { CloudAnalyticsLayoutBoundary } from './cloud-analytics-layout-boundary'
import { getCloudAnalyticsScope } from './request-boundary'

function isFrameEmbedded(): boolean {
  if (typeof window === 'undefined') return false
  try {
    return window.self !== window.top
  } catch {
    return true
  }
}

export function CloudAnalytics() {
  const { data: systemFeatures } = useQuery({
    ...systemFeaturesQueryOptions(),
    enabled: isClient,
  })

  if (!systemFeatures) return null

  const requestHost = typeof window !== 'undefined' ? window.location.host : null
  const scope = getCloudAnalyticsScope({
    cookieYesSiteKey: COOKIEYES_SITE_KEY,
    deploymentEdition: systemFeatures.deployment_edition,
    isProd: IS_PROD,
    requestHost,
    webPrefix: WEB_PREFIX,
    appWebUrl: systemFeatures.webapp_url,
  })

  if (!scope) return <AnalyticsDisabled />

  const webAppOnly = scope === 'webapp'
  const cookieYesSiteKey = webAppOnly ? WEBAPP_COOKIEYES_SITE_KEY : COOKIEYES_SITE_KEY
  if (!cookieYesSiteKey.trim()) return <AnalyticsDisabled />

  const nonce = getRuntimeCspNonce()

  return (
    <CloudAnalyticsLayoutBoundary
      cookieYesSiteKey={cookieYesSiteKey}
      nonce={nonce}
      webAppOnly={webAppOnly}
      isEmbedded={isFrameEmbedded()}
    />
  )
}
