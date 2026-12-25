import type {
  LogExportResultResponse,
  LogExportRetryResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { ToastActionProps } from '@langgenius/dify-ui/toast'
import type { LogExportResultInput, LogExportResultScope } from './result-state'
import { createDialogHandle, Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { useInfiniteQuery, useIsMutating, useMutation, useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { toast } from '@/app/notifications'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { useCloudSandboxPlanStatus } from '@/features/logs/filters/cloud-sandbox-retention'
import { getHttpErrorStatus, isTransientHttpError } from '@/service/http-error'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { describeRequestError } from '@/service/request-error-message'
import { useLogExportDownload } from './download'
import { LogExportResultRetryContent } from './result-retry-dialog'
import {
  logExportResultApi,
  logExportResultInput,
  logExportResultsApi,
  useLogExportResultCrossTabSync,
  useLogExportResultScope,
  visibleLogExportProgressAtom,
} from './result-state'
import { formatLocalizedDateTime, inclusiveAgentLogEnd } from './utils'

type Result = LogExportResultResponse
type RetryDialogPayload = {
  result: Result
  task: LogExportRetryResponse
}

function resultInput(result: Result, query: LogExportResultScope): LogExportResultInput {
  return logExportResultInput(result.kind, result.app_id, result.task_id, query)
}

function canRetryRead(error: unknown) {
  return getHttpErrorStatus(error) === undefined || isTransientHttpError(error)
}

function availableResults(results: Result[], now: number, visibleProgress: ReadonlySet<string>) {
  return [
    ...new Map(
      results
        .filter(
          (result) => Date.parse(result.expires_at) > now && !visibleProgress.has(result.task_id),
        )
        .map((result) => [result.task_id, result]),
    ).values(),
  ]
}

function formatResultRange(
  result: Result,
  locale: string,
  timezone: string,
  t: ReturnType<typeof useTranslation<['appLog', 'common']>>['t'],
) {
  const start = result.start && formatLocalizedDateTime(result.start, locale, timezone, 'short')
  const endBound = result.kind === 'agent' ? inclusiveAgentLogEnd(result.end) : result.end
  const end = endBound && formatLocalizedDateTime(endBound, locale, timezone, 'short')
  if (start) {
    return end
      ? t(($) => $['export.lastRange'], { ns: 'appLog', start, end })
      : t(($) => $['export.lastFrom'], { ns: 'appLog', start })
  }
  return end
    ? t(($) => $['export.lastUntil'], { ns: 'appLog', end })
    : t(($) => $['filter.period.allTime'], { ns: 'appLog' })
}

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

export default function LogExportNotifications() {
  const { workspaceId, accountId, timezone } = useLogExportResultScope()
  const canExport = useAtomValue(isCurrentWorkspaceManagerAtom)
  const plan = useCloudSandboxPlanStatus()
  if (!workspaceId || !accountId || !canExport || plan !== 'unrestricted') return null

  return (
    <LogExportResultTracker
      key={`${workspaceId}:${accountId}`}
      scope={{ workspace_id: workspaceId, account_id: accountId }}
      timezone={timezone}
    />
  )
}

function LogExportResultTracker({
  scope,
  timezone,
}: {
  scope: LogExportResultScope
  timezone: string
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const { t: tRequestErrors } = useTranslation(['requestErrors'])
  const locale = useLocale()
  const queryClient = useQueryClient()
  const visibleProgress = useAtomValue(visibleLogExportProgressAtom)
  const [clock, setClock] = useState(() => Date.now())
  const [retryDialog] = useState(() => createDialogHandle<RetryDialogPayload>())
  const [retryDialogOpen, setRetryDialogOpen] = useState(false)
  const [dismissingIds, setDismissingIds] = useState<ReadonlySet<string>>(() => new Set())
  const [consumingIds, setConsumingIds] = useState<ReadonlySet<string>>(() => new Set())
  const syncedToastsRef = useRef<Map<string, string>>(new Map())
  const programmaticDismissIdsRef = useRef<Set<string>>(new Set())
  const handlersRef = useRef<{
    onAction: (taskId: string) => void
    onUserClose: (taskId: string) => void
  }>({
    onAction: () => {},
    onUserClose: () => {},
  })

  const options = logExportResultsApi.get.infiniteOptions({
    input: (offset: number) => ({ query: { ...scope, offset } }),
    initialPageParam: 0,
    getNextPageParam: (page) => page.next_offset ?? undefined,
    staleTime: 0,
    meta: { errorToast: false },
    retry: (count, error) => count < 1 && canRetryRead(error),
    refetchOnMount: 'always',
    refetchOnWindowFocus: 'always',
    refetchOnReconnect: 'always',
    refetchInterval: ({ state }) =>
      state.data?.pages[0]?.has_active && (!state.error || canRetryRead(state.error))
        ? 1500
        : false,
  })
  const query = useInfiniteQuery(options)
  const {
    download: downloadExport,
    cancel: cancelDownload,
    pending: downloadingAny,
    isPending: isDownloadPending,
  } = useLogExportDownload()
  const { mutate: dismissResult } = useMutation(logExportResultApi.delete.mutationOptions())
  const { mutate: consumeResult } = useMutation(
    logExportResultApi.delete.mutationOptions({ meta: { errorToast: false } }),
  )
  const {
    mutate: retryResult,
    isPending: isRetryPending,
    isError: isRetryError,
    error: retryError,
    variables: retryVariables,
  } = useMutation(logExportResultApi.post.mutationOptions({ meta: { errorToast: false } }))
  const retryPending = useIsMutating({ mutationKey: logExportResultApi.post.mutationKey() }) > 0

  const pageResults = query.data?.pages.flatMap((page) => page.results) ?? []
  const now = Math.max(clock, query.dataUpdatedAt)
  const readDenied = query.isError && !canRetryRead(query.error)
  const candidates =
    !query.isFetchedAfterMount || readDenied
      ? []
      : availableResults(pageResults, now, visibleProgress)
  const activeCandidates = candidates.filter((result) => !dismissingIds.has(result.task_id))
  const nextExpiry = Math.min(
    ...pageResults.map((result) => Date.parse(result.expires_at)).filter((expiry) => expiry > now),
  )
  const { fetchNextPage, hasNextPage, isFetching, isError } = query

  useEffect(() => {
    const synced = syncedToastsRef.current
    const programmatic = programmaticDismissIdsRef.current

    function dismissProgrammatically(id: string) {
      programmatic.add(id)
      try {
        toast.dismiss(id)
      } finally {
        programmatic.delete(id)
      }
      synced.delete(id)
    }

    const resultsById = new Map(activeCandidates.map((result) => [result.task_id, result]))
    const retryingTaskId = isRetryPending ? retryVariables.params.task_id : undefined

    handlersRef.current = {
      onAction: (taskId) => {
        const result = resultsById.get(taskId)
        if (!result) return
        if (result.status === 'ready') {
          if (consumingIds.has(result.task_id) || isDownloadPending(result.task_id)) return
          void (async () => {
            const outcome = await downloadExport({
              kind: result.kind,
              workspaceId: scope.workspace_id,
              appId: result.app_id,
              taskId: result.task_id,
            })
            if (!outcome.ok && outcome.aborted) return
            if (outcome.ok || outcome.code === 'expired') {
              setConsumingIds((ids) => addId(ids, result.task_id))
              consumeResult(resultInput(result, scope), {
                onSettled: () => {
                  setConsumingIds((ids) => removeId(ids, result.task_id))
                  setDismissingIds((ids) => removeId(ids, result.task_id))
                },
              })
            }
          })()
        } else {
          if (retryDialogOpen || retryPending || isRetryPending) return
          retryResult(resultInput(result, scope), {
            onSuccess: (task) => {
              retryDialog.openWithPayload({ result, task })
            },
            onSettled: () => {
              setDismissingIds((ids) => removeId(ids, result.task_id))
            },
          })
        }
      },
      onUserClose: (taskId) => {
        if (programmatic.has(taskId)) return
        synced.delete(taskId)
        cancelDownload(taskId)
        if (consumingIds.has(taskId) || retryingTaskId === taskId) {
          setDismissingIds((ids) => addId(ids, taskId))
          return
        }
        const result = resultsById.get(taskId)
        if (!result) return
        setDismissingIds((ids) => addId(ids, taskId))
        dismissResult(resultInput(result, scope), {
          onSettled: () => setDismissingIds((ids) => removeId(ids, taskId)),
        })
      },
    }

    for (const id of synced.keys()) {
      if (!resultsById.has(id)) dismissProgrammatically(id)
    }

    // Add oldest first so the newest result sits at the front of the toast stack.
    for (const result of [...activeCandidates].reverse()) {
      const ready = result.status === 'ready'
      const title = ready
        ? t(($) => $['export.notificationReady'], { ns: 'appLog' })
        : t(($) => $['export.notificationFailed'], { ns: 'appLog' })
      const range = formatResultRange(result, locale, timezone, t)
      const summary = `${result.app_name} · ${range}`
      const retryErrorMessage =
        !ready && isRetryError && retryVariables.params.task_id === result.task_id
          ? describeRequestError(retryError, {
              t: tRequestErrors,
              fallback: t(($) => $['export.failed'], { ns: 'appLog' }),
            })
          : null
      const actionLabel = ready
        ? t(($) => $['operation.download'], { ns: 'common' })
        : t(($) => $['export.tryAgain'], { ns: 'appLog' })
      const actionDisabled =
        consumingIds.has(result.task_id) ||
        isDownloadPending(result.task_id) ||
        (!ready && (isRetryPending || retryPending || retryDialogOpen))
      const signature = JSON.stringify([
        result.status,
        title,
        summary,
        retryErrorMessage,
        actionLabel,
        actionDisabled,
      ])
      const previousSignature = synced.get(result.task_id)
      if (previousSignature === signature) continue

      const description = retryErrorMessage ? (
        <>
          <span>{summary}</span>
          <span role="alert" className="mt-1 block text-text-destructive">
            {retryErrorMessage}
          </span>
        </>
      ) : (
        summary
      )
      const actionProps: ToastActionProps = {
        children: actionLabel,
        variant: ready ? 'primary' : 'secondary',
        disabled: actionDisabled,
        onClick: () => handlersRef.current.onAction(result.task_id),
      }
      const onClose = () => handlersRef.current.onUserClose(result.task_id)

      if (previousSignature === undefined) {
        ;(ready ? toast.success : toast.error)(title, {
          id: result.task_id,
          description,
          timeout: 0,
          actionProps,
          onClose,
        })
      } else {
        toast.update(result.task_id, {
          type: ready ? 'success' : 'error',
          title,
          description,
          timeout: 0,
          actionProps,
          onClose,
        })
      }
      synced.set(result.task_id, signature)
    }
  }, [
    activeCandidates,
    cancelDownload,
    consumeResult,
    consumingIds,
    dismissResult,
    downloadExport,
    isDownloadPending,
    isRetryError,
    isRetryPending,
    locale,
    retryDialog,
    retryDialogOpen,
    retryError,
    retryPending,
    retryResult,
    retryVariables,
    scope,
    t,
    tRequestErrors,
    timezone,
  ])

  useEffect(() => {
    const synced = syncedToastsRef.current
    const programmatic = programmaticDismissIdsRef.current
    return () => {
      for (const id of synced.keys()) {
        programmatic.add(id)
        try {
          toast.dismiss(id)
        } finally {
          programmatic.delete(id)
        }
      }
      synced.clear()
    }
  }, [])

  useEffect(() => {
    if (
      !hasNextPage ||
      isFetching ||
      isError ||
      dismissingIds.size > 0 ||
      consumingIds.size > 0 ||
      downloadingAny ||
      retryPending ||
      activeCandidates.length > 0
    )
      return
    void fetchNextPage()
  }, [
    activeCandidates.length,
    consumingIds.size,
    dismissingIds.size,
    downloadingAny,
    fetchNextPage,
    hasNextPage,
    isError,
    isFetching,
    retryPending,
  ])

  useLogExportResultCrossTabSync(queryClient)

  // An idle tracker still drops a toast at its real deadline, without a periodic request.
  useEffect(() => {
    if (!Number.isFinite(nextExpiry)) return
    const timer = window.setTimeout(
      () => {
        setClock(Date.now())
        void invalidateQueryKeys(queryClient, [logExportResultsApi.get.key()])
      },
      Math.max(0, nextExpiry - Date.now() + 1),
    )
    return () => window.clearTimeout(timer)
  }, [nextExpiry, queryClient])

  return (
    <Dialog
      handle={retryDialog}
      onOpenChange={(open, eventDetails) => {
        if (!open && retryPending && eventDetails.reason !== 'imperative-action') {
          eventDetails.cancel()
          return
        }
        setRetryDialogOpen(open)
      }}
    >
      {({ payload }) => (
        <DialogContent>
          {payload && (
            <LogExportResultRetryContent
              key={payload.task.task_id}
              open={retryDialogOpen}
              scope={scope}
              result={payload.result}
              initialTask={payload.task}
              onClose={() => retryDialog.close()}
            />
          )}
        </DialogContent>
      )}
    </Dialog>
  )
}
