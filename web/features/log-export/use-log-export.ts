import type {
  LogExportApiNamespace,
  LogExportEmailState,
  LogExportLatestTask,
  LogExportStatusApi,
  LogExportTaskStatus,
} from './types'
import {
  keepPreviousData,
  skipToken,
  useMutation,
  useQuery,
  useSuspenseQuery,
} from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { isTransientHttpError } from '@/service/http-error'
import { isLogExportActive } from './types'

const READY_EMAIL_WAIT_TIMEOUT_MS = 10_000
const DOWNLOAD_ERROR_QUERY_PARAM = 'export_download_error'

const downloadErrorTranslationKey = {
  expired: 'export.downloadExpired',
  not_ready: 'export.downloadNotReady',
  forbidden: 'export.downloadForbidden',
  failed: 'export.downloadFailed',
} as const

export function useLogExportDownloadErrorNotice() {
  const { t } = useTranslation(['appLog'])

  useEffect(() => {
    const url = new URL(window.location.href)
    const code = url.searchParams.get(DOWNLOAD_ERROR_QUERY_PARAM)
    if (!code) return
    url.searchParams.delete(DOWNLOAD_ERROR_QUERY_PARAM)
    window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`)
    const key = Object.hasOwn(downloadErrorTranslationKey, code)
      ? downloadErrorTranslationKey[code as keyof typeof downloadErrorTranslationKey]
      : downloadErrorTranslationKey.failed
    toast.error(t(($) => $[key], { ns: 'appLog' }))
  }, [t])
}

type LogExportPhase = 'checking' | 'exporting' | 'retry-status' | 'selecting'

export type LogExportCancellation = {
  pending: boolean
  error: unknown
  onCancel: () => void
}

type LogExportEmailNotification = {
  state: LogExportEmailState
  pending: boolean
  updateError: unknown
  onChange: (enabled: boolean) => void
}

const retryTransientOnce = (failureCount: number, error: unknown) =>
  isTransientHttpError(error) && failureCount < 1

export function useLogExportFilters<
  TParams extends Record<string, string>,
  TPreviewQuery,
  TPreviewData,
  TLatestTask extends LogExportLatestTask,
  TCreateBody,
  TLatestError = Error,
  TPreviewError = Error,
  TCreateError = Error,
  TStatusError = Error,
>({
  exportsApi,
  params,
  query,
  onCreated,
  onCreateSettled,
}: {
  exportsApi: LogExportApiNamespace<
    TParams,
    TPreviewQuery,
    TPreviewData,
    TLatestTask,
    TCreateBody,
    TLatestError,
    TPreviewError,
    TCreateError,
    TStatusError
  >
  params: TParams
  query: TPreviewQuery
  onCreated: (task: LogExportTaskStatus) => void
  onCreateSettled?: () => void
}) {
  const [initialCheckSettled, setInitialCheckSettled] = useState(false)
  const [taskIdAtSubmit, setTaskIdAtSubmit] = useState<string>()

  const latest = useQuery(
    exportsApi.latest.get.queryOptions({
      input: { params },
      meta: { errorToast: false },
      staleTime: 0,
      retry: retryTransientOnce,
      refetchOnWindowFocus: false,
      refetchOnReconnect: false,
      refetchInterval: ({ state }) =>
        state.status !== 'error' && isLogExportActive(state.data?.task?.status) ? 1500 : false,
    }),
  )

  if (!initialCheckSettled && !latest.isFetching) setInitialCheckSettled(true)

  const createMutation = useMutation(
    exportsApi.post.mutationOptions({
      meta: { errorToast: false },
      onSuccess: onCreated,
      onSettled: onCreateSettled,
    }),
  )

  const latestData = latest.isError && latest.data === undefined ? undefined : latest.data
  const task = latestData?.task ?? null
  const taskInProgress = isLogExportActive(task?.status)
  // An export can finish before the client learns that its create response was lost.
  const recoveredTask = task != null && (taskInProgress || task.task_id !== taskIdAtSubmit)
  const checking = latest.isPending || (latest.isRefetching && !initialCheckSettled)
  const statusFailed = latest.isError && latestData === undefined

  const phase: LogExportPhase =
    createMutation.isPending || taskInProgress
      ? 'exporting'
      : checking
        ? 'checking'
        : statusFailed
          ? 'retry-status'
          : 'selecting'

  const preview = useQuery(
    exportsApi.preview.get.queryOptions({
      input: phase === 'selecting' ? { params, query } : skipToken,
      meta: { errorToast: false },
      staleTime: 0,
      retry: false,
      refetchOnWindowFocus: false,
      placeholderData: keepPreviousData,
    }),
  )

  return {
    phase,
    task,
    latestError: statusFailed ? latest.error : null,
    submitting: createMutation.isPending,
    createError: createMutation.error != null && !recoveredTask ? createMutation.error : null,
    preview: preview.isError ? undefined : preview.data,
    pendingPreview: preview.isPending || preview.isPlaceholderData || preview.isFetching,
    create: (body: TCreateBody) => {
      setTaskIdAtSubmit(task?.task_id)
      createMutation.mutate({ params, body })
    },
    retryStatus: () => {
      setInitialCheckSettled(false)
      void latest.refetch()
    },
  }
}

export function useLogExportProgress<TParams extends Record<string, string>, TStatusError = Error>({
  byTaskId,
  params,
  initialTask,
}: {
  byTaskId: LogExportStatusApi<TParams, TStatusError>
  params: TParams & { task_id: string }
  initialTask: LogExportTaskStatus
}) {
  const { data: isEmailSetup } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ is_email_setup }) => is_email_setup,
  })
  const readyEmailWaitDeadlineRef = useRef<number | null>(null)

  const statusQuery = useQuery(
    byTaskId.get.queryOptions({
      input: { params },
      meta: { errorToast: false },
      placeholderData: initialTask,
      staleTime: 0,
      retry: retryTransientOnce,
      refetchOnWindowFocus: false,
      refetchInterval: ({ state }) => {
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
      },
    }),
  )

  const emailMutation = useMutation(
    byTaskId.put.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  const task = statusQuery.data
  const emailState = task?.email_notification
  const emailStatusLoading = !task || statusQuery.isPlaceholderData
  const emailUpdate = emailMutation.variables
  const emailUpdateForTask =
    emailUpdate && emailUpdate.params.task_id === params.task_id ? emailUpdate.body : undefined
  const emailUpdateFailed =
    emailMutation.isError &&
    emailUpdateForTask != null &&
    emailState !== 'queued' &&
    (emailUpdateForTask.enabled
      ? emailState === 'off' || task?.status === 'ready'
      : emailState === 'waiting')

  const emailNotification: LogExportEmailNotification | undefined =
    isEmailSetup && (emailStatusLoading || emailState != null)
      ? {
          state: emailState ?? 'off',
          pending: emailStatusLoading || (!!emailUpdateForTask && emailMutation.isPending),
          updateError: emailUpdateFailed ? emailMutation.error : null,
          onChange: (enabled: boolean) => emailMutation.mutate({ params, body: { enabled } }),
        }
      : undefined

  return {
    task,
    statusError: statusQuery.isError ? statusQuery.error : null,
    emailNotification,
    retry: () => {
      void statusQuery.refetch()
    },
  }
}
