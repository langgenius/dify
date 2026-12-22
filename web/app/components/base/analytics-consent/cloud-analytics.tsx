import { COOKIEYES_SITE_KEY, IS_PROD, WEB_PREFIX, WEBAPP_COOKIEYES_SITE_KEY } from '@/config'
import { getOptionalSystemFeatures } from '@/features/system-features/server'
import { headers } from '@/next/headers'
import { AnalyticsDisabled } from './analytics-disabled'
import { CloudAnalyticsLayoutBoundary } from './cloud-analytics-layout-boundary'
import { getCloudAnalyticsScope } from './request-boundary'

export async function CloudAnalytics() {
  const systemFeatures = await getOptionalSystemFeatures()

  if (!systemFeatures) return null

  const requestHeaders = await headers()
  const requestHost = requestHeaders.get('x-forwarded-host') || requestHeaders.get('host')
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

  const nonce = requestHeaders.get('x-nonce') ?? undefined
  const fetchDestination = requestHeaders.get('sec-fetch-dest')

  return (
    <CloudAnalyticsLayoutBoundary
      cookieYesSiteKey={cookieYesSiteKey}
      nonce={nonce}
      webAppOnly={webAppOnly}
      isEmbedded={fetchDestination === 'iframe' || fetchDestination === 'frame'}
    />
  )
}
