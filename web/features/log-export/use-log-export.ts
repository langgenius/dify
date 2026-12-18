import type { DialogProps } from '@langgenius/dify-ui/dialog'
import type { ProcedureUtils } from '@orpc/tanstack-query'
import type { MutationKey, QueryKey } from '@tanstack/react-query'
import type { RefObject } from 'react'
import type { ZodType } from 'zod'
import type { LogExportDownloadErrorCode } from './download-error'
import type {
  LogExportCancellation,
  LogExportCancelProcedure,
  LogExportEmailNotification,
  LogExportKind,
  LogExportLatestTask,
  LogExportPhase,
  LogExportSubmission,
  LogExportTaskStatus,
} from './types'
import type { ConsoleClientContext } from '@/service/console'
import { useIsMutating, useMutation, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { parseAsString, useQueryState } from 'nuqs'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { toast } from '@/app/notifications'
import { currentWorkspaceIdAtom } from '@/context/workspace-state'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { isTransientHttpError } from '@/service/http-error'
import { isLogExportDownloadErrorCode, LOG_EXPORT_DOWNLOAD_ERROR_PARAM } from './download-error'
import {
  logExportSubmissionStorageKey,
  readLogExportSubmissionBody,
  writeLogExportSubmission,
} from './submission-storage'
import { isLogExportActive, logExportDownloadHref } from './utils'

const READY_EMAIL_WAIT_TIMEOUT_MS = 10_000

const downloadErrorTranslationKey: Record<
  LogExportDownloadErrorCode,
  | 'export.downloadExpired'
  | 'export.downloadNotReady'
  | 'export.downloadForbidden'
  | 'export.downloadFailed'
> = {
  expired: 'export.downloadExpired',
  not_ready: 'export.downloadNotReady',
  forbidden: 'export.downloadForbidden',
  failed: 'export.downloadFailed',
}

export function useLogExportDownloadErrorNotice() {
  const { t } = useTranslation(['appLog'])
  const [code, setCode] = useQueryState(
    LOG_EXPORT_DOWNLOAD_ERROR_PARAM,
    parseAsString.withOptions({ history: 'replace' }),
  )
  const handledCodeRef = useRef<string | null>(null)

  useEffect(() => {
    if (!code) {
      handledCodeRef.current = null
      return
    }
    if (handledCodeRef.current === code) return
    handledCodeRef.current = code
    const key = isLogExportDownloadErrorCode(code)
      ? downloadErrorTranslationKey[code]
      : downloadErrorTranslationKey.failed
    toast.error(t(($) => $[key], { ns: 'appLog' }))
    void setCode(null)
  }, [code, setCode, t])
}

export const retryLogExportTransientOnce = (failureCount: number, error: unknown) =>
  isTransientHttpError(error) && failureCount < 1

export const logExportLatestQueryConfig = {
  meta: { errorToast: false },
  staleTime: 0,
  retry: retryLogExportTransientOnce,
  refetchOnWindowFocus: false,
  refetchOnReconnect: false,
  refetchInterval: ({
    state,
  }: {
    state: { status: string; data?: { task: LogExportLatestTask | null } }
  }) => (state.status !== 'error' && isLogExportActive(state.data?.task?.status) ? 1500 : false),
} as const

export const logExportPreviewQueryConfig = {
  meta: { errorToast: false },
  staleTime: 0,
  retry: false,
  refetchOnWindowFocus: false,
} as const

export function useLogExportOpen(createMutationKey: MutationKey) {
  const [open, setOpen] = useState(false)
  const isCreating = useIsMutating({ mutationKey: createMutationKey }) > 0

  const onOpenChange: NonNullable<DialogProps['onOpenChange']> = (next, details) => {
    if (!next && isCreating) {
      details.cancel()
      return
    }
    setOpen(next)
  }

  return {
    open,
    onOpenChange,
    close: () => setOpen(false),
  }
}

export function useLogExportFileUrl(kind: LogExportKind, appId: string) {
  const workspaceId = useAtomValue(currentWorkspaceIdAtom)
  return (taskId: string) =>
    logExportDownloadHref({ workspaceId: workspaceId || undefined, kind, appId, taskId })
}

type LogExportCreateInput<TParams, TBody> = { params: TParams; body: TBody }

export function useLogExportCreation<TParams, TBody, TTask extends LogExportTaskStatus, TError>(
  post: Pick<
    ProcedureUtils<ConsoleClientContext, LogExportCreateInput<TParams, TBody>, TTask, TError>,
    'mutationOptions'
  >,
  lastSubmissionRef: RefObject<LogExportSubmission<LogExportCreateInput<TParams, TBody>> | null>,
  {
    kind,
    targetId,
    params,
    bodySchema,
    timezone,
  }: {
    kind: LogExportKind
    targetId: string
    params: TParams
    bodySchema: ZodType<TBody>
    timezone?: string
  },
) {
  type Submission = LogExportSubmission<LogExportCreateInput<TParams, TBody>>
  const workspaceId = useAtomValue(currentWorkspaceIdAtom)
  const storageKey = logExportSubmissionStorageKey(workspaceId, kind, targetId)
  const queryClient = useQueryClient()
  const [progress, setProgress] = useState<{
    task: LogExportTaskStatus
    submission?: Submission
  } | null>(null)
  const [retryStatusCheck, setRetryStatusCheck] = useState<{
    pending: boolean
    error: unknown
  } | null>(null)
  const createMutation = useMutation(
    post.mutationOptions({
      meta: { errorToast: false },
      onMutate: () => ({ storageKey, timezone }),
      onSuccess: (task, input, scope) => {
        const submission = { taskId: task.task_id, input, ...scope }
        lastSubmissionRef.current = submission
        if (submission.storageKey) {
          writeLogExportSubmission(submission.storageKey, {
            taskId: submission.taskId,
            timezone: submission.timezone,
            body: input.body,
          })
        }
        setRetryStatusCheck(null)
        setProgress({ task, submission })
      },
    }),
  )

  function isCurrentScope(submission: Submission) {
    return submission.storageKey === storageKey && submission.timezone === timezone
  }

  function reconcileRetry(taskId: string, latestQueryKey: QueryKey, previousUpdateCount: number) {
    const latest = queryClient.getQueryState<{ task: LogExportLatestTask | null }>(latestQueryKey)
    const refreshed = latest?.status === 'success' && latest.dataUpdateCount > previousUpdateCount
    const refreshedTask = refreshed ? (latest.data?.task ?? null) : undefined
    if (!refreshed || (refreshedTask?.task_id === taskId && refreshedTask.status !== 'failed')) {
      setRetryStatusCheck({ pending: false, error: latest?.error })
      return
    }
    setRetryStatusCheck(null)
    if (refreshedTask && refreshedTask.task_id !== taskId) setProgress(null)
  }

  function retryForProgress(
    markSubmitted: (previousTaskId: string) => void,
    latestQueryKey: QueryKey,
  ) {
    if (!progress?.submission || !isCurrentScope(progress.submission)) return
    const {
      task,
      submission: { input },
    } = progress
    return {
      pending: createMutation.isPending || Boolean(retryStatusCheck?.pending),
      creating: createMutation.isPending,
      requiresStatusCheck: retryStatusCheck !== null,
      error: retryStatusCheck ? retryStatusCheck.error : createMutation.error,
      onRetry: () => {
        if (retryStatusCheck?.pending || createMutation.isPending) return
        const previousUpdateCount = queryClient.getQueryState(latestQueryKey)?.dataUpdateCount ?? 0
        if (retryStatusCheck) {
          setRetryStatusCheck({ ...retryStatusCheck, pending: true })
          void queryClient.refetchQueries({ queryKey: latestQueryKey, exact: true }).then(() => {
            reconcileRetry(task.task_id, latestQueryKey, previousUpdateCount)
          })
          return
        }
        markSubmitted(task.task_id)
        createMutation.mutate(input, {
          // The shared mutation policy has finished refreshing latest when this callback runs.
          onError: () => reconcileRetry(task.task_id, latestQueryKey, previousUpdateCount),
        })
      },
    }
  }

  return {
    createMutation,
    progressTask: progress?.task,
    retryForProgress,
    viewProgress: (task: LogExportTaskStatus) => {
      setRetryStatusCheck(null)
      const saved = lastSubmissionRef.current
      if (saved?.taskId === task.task_id && isCurrentScope(saved)) {
        setProgress({ task, submission: saved })
        return
      }
      const body = storageKey
        ? readLogExportSubmissionBody(storageKey, task.task_id, timezone, bodySchema)
        : undefined
      const submission =
        body === undefined
          ? undefined
          : { taskId: task.task_id, input: { params, body }, storageKey, timezone }
      setProgress({ task, submission })
    },
  }
}

export function useLogExportCancellation<TParams extends { task_id: string }, TError>({
  cancel,
  onCanceled,
}: {
  cancel: LogExportCancelProcedure<TParams, TError>
  onCanceled: () => void
}) {
  const { t } = useTranslation(['appLog'])
  const mutation = useMutation(
    cancel.mutationOptions({
      meta: { errorToast: false },
      onSuccess: () => {
        toast.success(t(($) => $['export.canceled'], { ns: 'appLog' }))
      },
    }),
  )

  return {
    forTask: (params: TParams): LogExportCancellation => {
      const isCurrentTask = mutation.variables?.params.task_id === params.task_id
      return {
        pending: isCurrentTask && mutation.isPending,
        error: isCurrentTask && mutation.isError ? mutation.error : null,
        onCancel: () => mutation.mutate({ params }, { onSuccess: onCanceled }),
      }
    },
  }
}

export function useLogExportFiltersPhase({
  latest,
  submitting,
  createError,
  requiresUpgrade,
}: {
  latest: {
    data?: { task: LogExportLatestTask | null }
    isPending: boolean
    isFetching: boolean
    isFetchedAfterMount: boolean
    isError: boolean
    error: unknown
    refetch: () => Promise<unknown>
  }
  submitting: boolean
  createError: unknown
  requiresUpgrade: boolean
}) {
  const [taskIdAtSubmit, setTaskIdAtSubmit] = useState<string>()

  const task = latest.data?.task ?? null
  const taskActive = isLogExportActive(task?.status)
  // An export can finish before the client learns that its create response was lost.
  const recoveredTask = task != null && (taskActive || task.task_id !== taskIdAtSubmit)
  const statusFailed = latest.isError && (latest.data === undefined || taskActive)
  const checking =
    latest.isPending || !latest.isFetchedAfterMount || (statusFailed && latest.isFetching)

  let phase: LogExportPhase = 'selecting'
  if (requiresUpgrade) phase = 'upgrade'
  else if (submitting) phase = 'exporting'
  else if (checking) phase = 'checking'
  else if (statusFailed) phase = 'retry-status'
  else if (taskActive) phase = 'exporting'

  return {
    phase,
    filtersDisabled: phase !== 'selecting' && phase !== 'upgrade',
    taskInProgress: phase === 'exporting' && taskActive,
    latestError: statusFailed ? latest.error : null,
    createError: createError != null && !recoveredTask ? createError : null,
    markSubmitted: (previousTaskId = task?.task_id) => setTaskIdAtSubmit(previousTaskId),
    retryStatus: () => {
      void latest.refetch()
    },
  }
}

export function useLogExportProgressDisplay(task?: LogExportTaskStatus) {
  const { t } = useTranslation(['appLog'])
  const locale = useLocale()
  const progress = task?.progress
  const written = progress?.rows_written ?? 0
  const estimate = task?.estimated_rows
  const hasEstimate = estimate != null && estimate > 0
  const uploading = progress?.stage === 'uploading'
  const active = isLogExportActive(task?.status)
  const ready = task?.status === 'ready'

  let percentage: number | undefined
  if (ready) percentage = 100
  else if (hasEstimate)
    percentage = uploading ? 99 : Math.min(99, Math.floor((written / estimate) * 100))

  let rows: string | undefined
  if (active && hasEstimate && !uploading) {
    rows = t(($) => $['export.progressEstimatedRows'], {
      written: written.toLocaleString(locale),
      total: estimate.toLocaleString(locale),
    })
  } else if (progress && (ready || (active && (uploading || progress.stage === 'writing')))) {
    rows = t(($) => $['export.progressRows'], {
      count: written,
      written: written.toLocaleString(locale),
    })
  }

  const percentageLabel =
    percentage === undefined
      ? undefined
      : (percentage / 100).toLocaleString(locale, { style: 'percent' })
  return { percentage, percentageLabel, rows }
}

export function useLogExportProgressRefetchInterval() {
  const readyEmailWaitDeadlineRef = useRef<number | null>(null)

  return ({ state }: { state: { status: string; data?: LogExportTaskStatus } }) => {
    if (state.status === 'error') return false
    if (isLogExportActive(state.data?.status)) {
      readyEmailWaitDeadlineRef.current = null
      return 1500
    }
    if (state.data?.status === 'ready' && state.data.email_notification === 'waiting') {
      const now = Date.now()
      readyEmailWaitDeadlineRef.current ??= now + READY_EMAIL_WAIT_TIMEOUT_MS
      return now < readyEmailWaitDeadlineRef.current ? 1500 : false
    }
    readyEmailWaitDeadlineRef.current = null
    return false
  }
}

export function useLogExportEmailNotification({
  task,
  isPlaceholderData,
  taskId,
  emailMutation,
  onChange,
}: {
  task: LogExportTaskStatus | undefined
  isPlaceholderData: boolean
  taskId: string
  emailMutation: {
    variables?: { params: { task_id: string }; body: { enabled: boolean } }
    isPending: boolean
    isError: boolean
    error: unknown
  }
  onChange: (enabled: boolean) => void
}): LogExportEmailNotification | undefined {
  const { data: isEmailSetup } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ is_email_setup }) => is_email_setup,
  })

  const emailState = task?.email_notification
  const emailStatusLoading = !task || isPlaceholderData
  const emailUpdate = emailMutation.variables
  const emailUpdateForTask =
    emailUpdate && emailUpdate.params.task_id === taskId ? emailUpdate.body : undefined
  const emailUpdateFailed =
    emailMutation.isError &&
    emailUpdateForTask != null &&
    emailState !== 'queued' &&
    (emailUpdateForTask.enabled
      ? emailState === 'off' || task?.status === 'ready'
      : emailState === 'waiting')

  if (!isEmailSetup || (!emailStatusLoading && emailState == null)) return undefined

  return {
    state: emailState ?? 'off',
    pending: emailStatusLoading || (!!emailUpdateForTask && emailMutation.isPending),
    updateError: emailUpdateFailed ? emailMutation.error : null,
    onChange,
  }
}
