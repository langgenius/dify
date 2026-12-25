import type { LogExportDownloadErrorCode } from './download-error'
import type { LogExportKind } from './types'
import { useMutation } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { API_PREFIX } from '@/config'
import { consoleQuery } from '@/service/console'
import { isErrorHandled } from '@/service/handled-error'
import { getHttpErrorStatus } from '@/service/http-error'
import { downloadUrl } from '@/utils/download'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { logExportDownloadErrorKey } from './download-error'
import { addId, removeId } from './utils'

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

export function logExportLogsPagePath(kind: LogExportKind, appId: string): string {
  return kind === 'agent' ? `/agents/${appId}/logs` : `/app/${appId}/logs`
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
  const inFlightRef = useRef<Map<string, symbol>>(new Map())
  const mountedRef = useRef(true)

  const { mutateAsync: requestConversationDownloadUrl } = useMutation(
    consoleQuery.apps.byAppId.conversationLogExports.byTaskId.downloadUrl.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: requestWorkflowDownloadUrl } = useMutation(
    consoleQuery.apps.byAppId.workflowLogExports.byTaskId.downloadUrl.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: requestAgentDownloadUrl } = useMutation(
    consoleQuery.agent.byAgentId.logExports.byTaskId.downloadUrl.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )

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
      const token = Symbol(taskId)
      inFlightRef.current.set(taskId, token)
      setPendingTaskIds((ids) => addId(ids, taskId))
      const query = workspaceId ? { workspace_id: workspaceId } : undefined
      const isCurrent = () => mountedRef.current && inFlightRef.current.get(taskId) === token

      return await runWithCleanup(
        async () => {
          try {
            const response =
              kind === 'conversation'
                ? await requestConversationDownloadUrl({
                    params: { app_id: appId, task_id: taskId },
                    query,
                  })
                : kind === 'workflow'
                  ? await requestWorkflowDownloadUrl({
                      params: { app_id: appId, task_id: taskId },
                      query,
                    })
                  : await requestAgentDownloadUrl({
                      params: { agent_id: appId, task_id: taskId },
                      query,
                    })
            const resolvedUrl = resolveLogExportDownloadUrl(response.download_url)
            if (!isCurrent()) return { ok: false, aborted: true }
            triggerLogExportFileDownload(resolvedUrl)
            return { ok: true }
          } catch (error) {
            if (!isCurrent()) return { ok: false, aborted: true }
            const code = logExportDownloadErrorCode(error)
            if (!options?.silent && !isErrorHandled(error)) {
              const key = logExportDownloadErrorKey(code)
              toast.error(t(($) => $[key], { ns: 'appLog' }))
            }
            return { ok: false, aborted: false, error, code }
          }
        },
        () => {
          if (inFlightRef.current.get(taskId) === token) {
            inFlightRef.current.delete(taskId)
            if (mountedRef.current) setPendingTaskIds((ids) => removeId(ids, taskId))
          }
        },
      )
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
