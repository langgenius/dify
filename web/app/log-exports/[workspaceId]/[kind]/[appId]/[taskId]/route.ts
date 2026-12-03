import type { LogExportDownloadErrorCode } from '@/features/log-export/download-error'
import { validate as isUuid } from 'uuid'
import { LOG_EXPORT_DOWNLOAD_ERROR_PARAM } from '@/features/log-export/download-error'
import { resolveServerConsoleApiUrl } from '@/service/console/server'
import { basePath } from '@/utils/var'

const noStore = { 'Cache-Control': 'no-store' }
const authRetryParam = 'auth_retry'

function logsPagePath(
  kind: 'conversation' | 'workflow' | 'agent',
  app: string,
  error?: LogExportDownloadErrorCode,
) {
  const path = kind === 'agent' ? `${basePath}/agents/${app}/logs` : `${basePath}/app/${app}/logs`
  return error ? `${path}?${LOG_EXPORT_DOWNLOAD_ERROR_PARAM}=${error}` : path
}

function downloadErrorForStatus(status: number): LogExportDownloadErrorCode {
  if (status === 404) return 'expired'
  if (status === 409) return 'not_ready'
  if (status === 403) return 'forbidden'
  return 'failed'
}

export async function GET(
  request: Request,
  {
    params,
  }: { params: Promise<{ workspaceId: string; kind: string; appId: string; taskId: string }> },
) {
  const { workspaceId, kind, appId, taskId } = await params
  if (
    !isUuid(workspaceId) ||
    !isUuid(appId) ||
    !isUuid(taskId) ||
    (kind !== 'conversation' && kind !== 'workflow' && kind !== 'agent')
  ) {
    return new Response(null, { status: 404, headers: noStore })
  }

  const app = appId.toLowerCase()
  const task = taskId.toLowerCase()
  const downloadPath = `${basePath}/log-exports/${workspaceId}/${kind}/${app}/${task}`
  const filePath =
    kind === 'agent'
      ? `/agent/${app}/log-exports/${task}/file`
      : `/apps/${app}/${kind}-log-exports/${task}/file`
  const upstreamUrl = resolveServerConsoleApiUrl(
    `${filePath}?workspace_id=${workspaceId.toLowerCase()}`,
  )
  if (!upstreamUrl) return new Response(null, { status: 502, headers: noStore })
  const cookie = request.headers.get('cookie')

  let upstream: Response
  try {
    // oxlint-disable-next-line no-restricted-globals -- Preserve the native redirect or CSV response stream.
    upstream = await fetch(upstreamUrl, {
      headers: cookie ? { cookie } : undefined,
      cache: 'no-store',
      redirect: 'manual',
      signal: request.signal,
    })
  } catch {
    return new Response(null, { status: 502, headers: noStore })
  }

  if (upstream.status === 401) {
    void upstream.body?.cancel().catch(() => {})
    const alreadyRetried = new URL(request.url).searchParams.get(authRetryParam) === '1'
    if (alreadyRetried) {
      return new Response(null, {
        status: 303,
        headers: {
          ...noStore,
          Location: `${basePath}/signin?redirect_url=${encodeURIComponent(downloadPath)}`,
        },
      })
    }
    const returnPath = `${downloadPath}?${authRetryParam}=1`
    return new Response(null, {
      status: 303,
      headers: {
        ...noStore,
        Location: `${basePath}/auth/refresh?redirect_url=${encodeURIComponent(returnPath)}`,
      },
    })
  }

  if (upstream.status >= 300 && upstream.status < 400) {
    // The browser follows the signed storage URL directly.
    void upstream.body?.cancel().catch(() => {})
    const location = upstream.headers.get('Location')
    if (!location) return new Response(null, { status: 502, headers: noStore })
    return new Response(null, {
      status: upstream.status,
      headers: { ...noStore, Location: location },
    })
  }

  if (!upstream.ok) {
    void upstream.body?.cancel().catch(() => {})
    return new Response(null, {
      status: 303,
      headers: {
        ...noStore,
        Location: logsPagePath(kind, app, downloadErrorForStatus(upstream.status)),
      },
    })
  }

  const headers = new Headers(noStore)
  for (const name of ['Content-Type', 'Content-Disposition']) {
    const value = upstream.headers.get(name)
    if (value) headers.set(name, value)
  }
  return new Response(upstream.body, { status: upstream.status, headers })
}
