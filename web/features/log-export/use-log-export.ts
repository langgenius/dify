import type { MutationKey } from '@tanstack/react-query'
import type { LogExportDownloadErrorCode } from './download-error'
import type {
  LogExportCancellation,
  LogExportCancelProcedure,
  LogExportEmailNotification,
  LogExportKind,
  LogExportLatestTask,
  LogExportPhase,
  LogExportTaskStatus,
} from './types'
import {
  keepPreviousData,
  useIsMutating,
  useMutation,
  useSuspenseQuery,
} from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { parseAsString, useQueryState } from 'nuqs'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { currentWorkspaceIdAtom } from '@/context/workspace-state'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { isTransientHttpError } from '@/service/http-error'
import { isLogExportDownloadErrorCode, LOG_EXPORT_DOWNLOAD_ERROR_PARAM } from './download-error'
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
  placeholderData: keepPreviousData,
} as const

export type LogExportDialogState = {
  open: boolean
  progressTask: LogExportTaskStatus | null
  openProgress: (task: LogExportTaskStatus) => void
  fileUrlForTask: (taskId: string) => string | undefined
  handleOpenChange: (next: boolean) => boolean
  handleOpenChangeComplete: (open: boolean) => void
  closeCanceledTask: (taskId: string) => void
}

export function useLogExportDialog({
  kind,
  appId,
  createMutationKey,
}: {
  kind: LogExportKind
  appId: string
  createMutationKey: MutationKey
}): LogExportDialogState {
  const workspaceId = useAtomValue(currentWorkspaceIdAtom)
  const [open, setOpen] = useState(false)
  const [progressTask, setProgressTask] = useState<LogExportTaskStatus | null>(null)
  const isCreating = useIsMutating({ mutationKey: createMutationKey }) > 0

  const handleOpenChange = (next: boolean) => {
    if (!next && isCreating) return false
    if (next) setProgressTask(null)
    setOpen(next)
    return true
  }

  const handleOpenChangeComplete = (isOpen: boolean) => {
    if (!isOpen) setProgressTask(null)
  }

  const closeCanceledTask = (taskId: string) => {
    if (open && progressTask?.task_id === taskId) setOpen(false)
  }

  const fileUrlForTask = (taskId: string) =>
    logExportDownloadHref({ workspaceId: workspaceId || undefined, kind, appId, taskId })

  return {
    open,
    progressTask,
    openProgress: setProgressTask,
    fileUrlForTask,
    handleOpenChange,
    handleOpenChangeComplete,
    closeCanceledTask,
  }
}

export function useLogExportCancellation<TParams extends { task_id: string }, TError>({
  cancel,
  onCanceled,
}: {
  cancel: LogExportCancelProcedure<TParams, TError>
  onCanceled: (taskId: string) => void
}) {
  const { t } = useTranslation(['appLog'])
  const mutation = useMutation(
    cancel.mutationOptions({
      meta: { errorToast: false },
      onSuccess: (_task, { params }) => {
        onCanceled(params.task_id)
        toast.success(t(($) => $['export.canceled'], { ns: 'appLog' }))
      },
    }),
  )

  return {
    reset: mutation.reset,
    forTask: (params: TParams): LogExportCancellation => {
      const isCurrentTask = mutation.variables?.params.task_id === params.task_id
      return {
        pending: isCurrentTask && mutation.isPending,
        error: isCurrentTask && mutation.isError ? mutation.error : null,
        onCancel: () => mutation.mutate({ params }),
      }
    },
  }
}

export function useLogExportFiltersPhase({
  latest,
  submitting,
  createError,
}: {
  latest: {
    data?: { task: LogExportLatestTask | null }
    isPending: boolean
    isFetching: boolean
    isError: boolean
    error: unknown
    refetch: () => Promise<unknown>
  }
  submitting: boolean
  createError: unknown
}) {
  const [initialCheckSettled, setInitialCheckSettled] = useState(false)
  const [taskIdAtSubmit, setTaskIdAtSubmit] = useState<string>()

  if (!initialCheckSettled && !latest.isFetching) setInitialCheckSettled(true)

  const latestData = latest.isError && latest.data === undefined ? undefined : latest.data
  const task = latestData?.task ?? null
  const taskInProgress = isLogExportActive(task?.status)
  // An export can finish before the client learns that its create response was lost.
  const recoveredTask = task != null && (taskInProgress || task.task_id !== taskIdAtSubmit)
  const checking = latest.isPending || !initialCheckSettled
  const statusFailed = latest.isError && latestData === undefined

  const phase: LogExportPhase = submitting
    ? 'exporting'
    : checking
      ? 'checking'
      : taskInProgress
        ? 'exporting'
        : statusFailed
          ? 'retry-status'
          : 'selecting'

  return {
    phase,
    taskInProgress: phase !== 'checking' && taskInProgress,
    latestError: statusFailed ? latest.error : null,
    createError: createError != null && !recoveredTask ? createError : null,
    markSubmitted: () => setTaskIdAtSubmit(task?.task_id),
    retryStatus: () => {
      setInitialCheckSettled(false)
      void latest.refetch()
    },
  }
}

export function useLogExportProgressRefetchInterval() {
  const readyEmailWaitDeadlineRef = useRef<number | null>(null)

  return useCallback(({ state }: { state: { status: string; data?: LogExportTaskStatus } }) => {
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
  }, [])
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
