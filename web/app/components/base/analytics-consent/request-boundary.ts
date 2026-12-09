import type { DeploymentEdition } from '@dify/contracts/api/console/system-features/types.gen'

type CloudAnalyticsRequest = {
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
  deploymentEdition,
  isProd,
  requestHost,
  webPrefix,
  appWebUrl,
}: CloudAnalyticsRequest) {
  if (deploymentEdition !== 'CLOUD' || !isProd || !requestHost) return undefined

  const currentHost = requestHost.split(',')[0]?.trim().toLowerCase()
  if (currentHost && currentHost === getHost(webPrefix)) return 'console'
  if (currentHost && currentHost === getHost(appWebUrl)) return 'webapp'
  return undefined
}
