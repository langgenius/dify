import type { DeploymentEdition } from '@dify/contracts/api/console/system-features/types.gen'

type CloudAnalyticsRequest = {
  cookieYesSiteKey: string | undefined
  deploymentEdition: DeploymentEdition
  isProd: boolean
  requestHost: string | null
  webPrefix: string | undefined
  appWebUrl?: string
}

function getHost(url: string | undefined) {
  if (!url) return undefined
  try {
    return new URL(url).host.toLowerCase()
  } catch {
    return undefined
  }
}

export function getCloudAnalyticsScope({
  cookieYesSiteKey,
  deploymentEdition,
  isProd,
  requestHost,
  webPrefix,
  appWebUrl,
}: CloudAnalyticsRequest) {
  if (deploymentEdition !== 'CLOUD' || !isProd || !cookieYesSiteKey?.trim() || !requestHost)
    return undefined

  const currentHost = requestHost.split(',')[0]?.trim().toLowerCase()
  if (currentHost && currentHost === getHost(webPrefix)) return 'console'
  if (currentHost && currentHost === getHost(appWebUrl)) return 'webapp'
  return undefined
}
