import type { LogExportDownloadErrorCode } from './download-error'
import type { LogExportKind } from './types'
import { useMutation } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { API_PREFIX } from '@/config'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { downloadUrl } from '@/utils/download'
import { LOG_EXPORT_DOWNLOAD_ERROR_PARAM, logExportDownloadErrorKey } from './download-error'

const DOWNLOAD_FRAME_CLEANUP_MS = 60_000
let nextDownloadFrameId = 0

export type LogExportDownloadTarget = {
  kind: LogExportKind
  workspaceId?: string
  appId: string
  taskId: string
}

export type LogExportDownloadResult =
  | { ok: true }
  | { ok: false; aborted: true }
  | { ok: false; aborted: false; error: unknown; code: LogExportDownloadErrorCode }

function addId(ids: ReadonlySet<string>, id: string): ReadonlySet<string> {
  if (ids.has(id)) return ids
  const next = new Set(ids)
  next.add(id)
  return next
}

function removeId(ids: ReadonlySet<string>, id: string): ReadonlySet<string> {
  if (!ids.has(id)) return ids
  const next = new Set(ids)
  next.delete(id)
  return next
}

export function resolveLogExportDownloadUrl(
  downloadUrlValue: string,
  apiPrefix = API_PREFIX,
): string {
  if (/^https?:\/\//i.test(downloadUrlValue)) {
    const parsed = URL.parse(downloadUrlValue)
    if (parsed && (parsed.protocol === 'https:' || parsed.protocol === 'http:'))
      return downloadUrlValue
    throw new Error('Invalid log export download URL.')
  }

  if (downloadUrlValue.startsWith('/files/')) {
    const apiOriginPrefix = apiPrefix.replace(/\/+$/, '').replace(/\/console\/api$/, '')
    return `${apiOriginPrefix}${downloadUrlValue}`
  }

  throw new Error('Unsupported log export download URL.')
}

export function logExportDownloadErrorCode(error: unknown): LogExportDownloadErrorCode {
  const status = getHttpErrorStatus(error)
  if (status === 404) return 'expired'
  if (status === 409) return 'not_ready'
  if (status === 403) return 'forbidden'
  return 'failed'
}

export function logExportLogsPagePath(
  kind: LogExportKind,
  appId: string,
  error?: LogExportDownloadErrorCode,
): string {
  const path = kind === 'agent' ? `/agents/${appId}/logs` : `/app/${appId}/logs`
  return error ? `${path}?${LOG_EXPORT_DOWNLOAD_ERROR_PARAM}=${error}` : path
}

/**
 * Triggers the file download inside a hidden sandboxed iframe so an unexpected error page or
 * unreachable storage/files host cannot navigate away from the active Console SPA tab.
 */
export function triggerLogExportFileDownload(url: string) {
  const frameName = `log-export-${++nextDownloadFrameId}`
  const iframe = document.createElement('iframe')
  iframe.hidden = true
  iframe.name = frameName
  iframe.tabIndex = -1
  iframe.setAttribute('aria-hidden', 'true')
  iframe.setAttribute('sandbox', 'allow-downloads')
  document.body.appendChild(iframe)
  downloadUrl({
    url,
    target: frameName,
    // noopener would open a new context instead of targeting the hidden iframe.
    rel: '',
    referrerPolicy: 'no-referrer',
  })
  window.setTimeout(() => {
    iframe.remove()
  }, DOWNLOAD_FRAME_CLEANUP_MS)
}

export function useLogExportDownload() {
  const { t } = useTranslation(['appLog'])
  const [pendingTaskIds, setPendingTaskIds] = useState<ReadonlySet<string>>(() => new Set())
  const inFlightRef = useRef<Map<string, number>>(new Map())
  const nextTokenRef = useRef(0)
  const mountedRef = useRef(true)

  const conversationMutation = useMutation(
    consoleQuery.apps.byAppId.conversationLogExports.byTaskId.downloadUrl.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const workflowMutation = useMutation(
    consoleQuery.apps.byAppId.workflowLogExports.byTaskId.downloadUrl.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const agentMutation = useMutation(
    consoleQuery.agent.byAgentId.logExports.byTaskId.downloadUrl.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  const { mutateAsync: requestConversationDownloadUrl } = conversationMutation
  const { mutateAsync: requestWorkflowDownloadUrl } = workflowMutation
  const { mutateAsync: requestAgentDownloadUrl } = agentMutation

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const cancel = useCallback((taskId: string) => {
    if (!inFlightRef.current.delete(taskId)) return
    setPendingTaskIds((ids) => removeId(ids, taskId))
  }, [])

  const download = useCallback(
    async (
      { kind, workspaceId, appId, taskId }: LogExportDownloadTarget,
      options?: { silent?: boolean },
    ): Promise<LogExportDownloadResult> => {
      if (inFlightRef.current.has(taskId)) return { ok: false, aborted: true }
      const token = ++nextTokenRef.current
      inFlightRef.current.set(taskId, token)
      setPendingTaskIds((ids) => addId(ids, taskId))
      const query = workspaceId ? { workspace_id: workspaceId } : undefined
      const isCurrent = () => mountedRef.current && inFlightRef.current.get(taskId) === token

      try {
        let response: { download_url: string }
        switch (kind) {
          case 'conversation':
            response = await requestConversationDownloadUrl({
              params: { app_id: appId, task_id: taskId },
              query,
            })
            break
          case 'workflow':
            response = await requestWorkflowDownloadUrl({
              params: { app_id: appId, task_id: taskId },
              query,
            })
            break
          case 'agent':
            response = await requestAgentDownloadUrl({
              params: { agent_id: appId, task_id: taskId },
              query,
            })
            break
        }
        const resolvedUrl = resolveLogExportDownloadUrl(response.download_url)
        if (!isCurrent()) return { ok: false, aborted: true }
        triggerLogExportFileDownload(resolvedUrl)
        return { ok: true }
      } catch (error) {
        if (!isCurrent()) return { ok: false, aborted: true }
        const code = logExportDownloadErrorCode(error)
        if (!options?.silent && getHttpErrorStatus(error) !== 401) {
          const key = logExportDownloadErrorKey(code)
          toast.error(t(($) => $[key], { ns: 'appLog' }))
        }
        return { ok: false, aborted: false, error, code }
      } finally {
        if (inFlightRef.current.get(taskId) === token) {
          inFlightRef.current.delete(taskId)
          if (mountedRef.current) setPendingTaskIds((ids) => removeId(ids, taskId))
        }
      }
    },
    [requestAgentDownloadUrl, requestConversationDownloadUrl, requestWorkflowDownloadUrl, t],
  )

  const isPending = useCallback((taskId: string) => pendingTaskIds.has(taskId), [pendingTaskIds])

  return {
    download,
    cancel,
    pending: pendingTaskIds.size > 0,
    isPending,
  }
}
