import type { LogExportStatus } from '@dify/contracts/api/console/apps/types.gen'
import type { LogExportKind } from './types'
import { basePath } from '@/utils/var'

export const LOG_EXPORT_AUTO_DOWNLOAD_PARAM = 'auto_download'

export function canUseLogExportDownloadFrame(headers: Headers) {
  const destination = headers.get('sec-fetch-dest')
  // Browsers can omit Fetch Metadata on HTTP. The download response still enforces same-origin framing.
  return destination === null || destination === 'iframe'
}

export function isLogExportActive(status: LogExportStatus | undefined) {
  return status === 'pending' || status === 'processing'
}

export function logExportDownloadHref({
  workspaceId,
  kind,
  appId,
  taskId,
}: {
  workspaceId?: string
  kind: LogExportKind
  appId: string
  taskId: string
}) {
  if (!workspaceId) return undefined
  return `${basePath}/log-exports/${workspaceId}/${kind}/${appId}/${taskId}`
}
