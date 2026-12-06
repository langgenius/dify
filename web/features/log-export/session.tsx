import type { MutationKey } from '@tanstack/react-query'
import type { ReactNode, RefObject } from 'react'
import type { ZodType } from 'zod'
import type {
  LastLogExportDetails,
  LogExportCounts,
  LogExportKind,
  LogExportLatestTask,
  LogExportProcedures,
  LogExportSubmission,
  LogExportTaskStatus,
} from './types'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useRef } from 'react'
import { LogExportFiltersForm, LogExportTrigger } from './dialog'
import { LogExportProgress } from './progress-content'
import {
  logExportLatestQueryConfig,
  logExportPreviewQueryConfig,
  useLogExportCancellation,
  useLogExportCreation,
  useLogExportFileUrl,
  useLogExportFiltersPhase,
  useLogExportOpen,
} from './use-log-export'

type LastLogExportSummary = Omit<LastLogExportDetails, 'task' | 'fileUrl' | 'onViewProgress'>

export function LogExportDialog<TInput>({
  createMutationKey,
  planState,
  children,
}: {
  createMutationKey: MutationKey
  planState: CloudSandboxPlanState
  children: (session: {
    open: boolean
    onCanceled: () => void
    lastSubmissionRef: RefObject<LogExportSubmission<TInput> | null>
  }) => ReactNode
}) {
  const dialog = useLogExportOpen(createMutationKey)
  const lastSubmissionRef = useRef<LogExportSubmission<TInput> | null>(null)

  return (
    <Dialog open={dialog.open} onOpenChange={dialog.onOpenChange}>
      <LogExportTrigger disabled={planState === 'pending'} />
      <DialogContent>
        {planState !== 'pending' &&
          children({
            open: dialog.open,
            onCanceled: dialog.close,
            lastSubmissionRef,
          })}
      </DialogContent>
    </Dialog>
  )
}

export function LogExportSession<
  TParams extends Record<string, string>,
  TPreviewQuery,
  TPreviewData,
  TCreateBody,
  TTask extends LogExportTaskStatus,
  TLatestTask extends LogExportLatestTask,
  TError,
>({
  kind,
  targetId,
  params,
  appName,
  timezone,
  submissionTimezone,
  planState,
  open,
  onCanceled,
  lastSubmissionRef,
  exportsApi,
  bodySchema,
  previewQuery,
  previewDescription,
  getCounts,
  getLastExportDetails,
  createBody,
  children,
}: {
  kind: LogExportKind
  targetId: string
  params: TParams
  appName: string
  timezone: string
  submissionTimezone?: string
  planState: CloudSandboxPlanState
  open: boolean
  onCanceled: () => void
  lastSubmissionRef: RefObject<LogExportSubmission<{ params: TParams; body: TCreateBody }> | null>
  exportsApi: LogExportProcedures<
    TParams,
    TPreviewQuery,
    TPreviewData,
    TCreateBody,
    TTask,
    TLatestTask,
    TError
  >
  bodySchema: ZodType<TCreateBody>
  previewQuery: TPreviewQuery
  previewDescription: string
  getCounts: (preview: TPreviewData) => LogExportCounts | undefined
  getLastExportDetails: (task: TLatestTask) => LastLogExportSummary
  createBody: (counts: LogExportCounts | undefined) => TCreateBody
  children: (state: { disabled: boolean; requiresUpgrade: boolean }) => ReactNode
}) {
  const requiresUpgrade = planState === 'sandbox'
  const fileUrlForTask = useLogExportFileUrl(kind, targetId)
  const cancellation = useLogExportCancellation({
    cancel: exportsApi.byTaskId.cancel.post,
    onCanceled,
  })
  const { createMutation, progressTask, retryForProgress, viewProgress } = useLogExportCreation(
    exportsApi.post,
    lastSubmissionRef,
    { kind, targetId, params, bodySchema, timezone: submissionTimezone },
  )
  const latest = useQuery(
    exportsApi.latest.get.queryOptions({
      input: requiresUpgrade ? skipToken : { params },
      ...logExportLatestQueryConfig,
      refetchInterval: progressTask ? false : logExportLatestQueryConfig.refetchInterval,
    }),
  )
  const {
    phase,
    filtersDisabled: disabled,
    taskInProgress,
    latestError,
    createError,
    markSubmitted,
    retryStatus,
  } = useLogExportFiltersPhase({
    latest,
    submitting: createMutation.isPending,
    createError: createMutation.error,
    requiresUpgrade,
  })
  const preview = useQuery(
    exportsApi.preview.get.queryOptions({
      input: !progressTask && phase === 'selecting' ? { params, query: previewQuery } : skipToken,
      ...logExportPreviewQueryConfig,
    }),
  )

  if (progressTask && planState === 'unrestricted') {
    return (
      <LogExportProgress
        key={progressTask.task_id}
        open={open}
        byTaskId={exportsApi.byTaskId}
        params={{ ...params, task_id: progressTask.task_id }}
        appName={appName}
        initialTask={progressTask}
        fileUrl={fileUrlForTask(progressTask.task_id)}
        cancellation={cancellation}
        retryExport={retryForProgress(
          markSubmitted,
          exportsApi.latest.get.queryKey({ input: { params } }),
        )}
      />
    )
  }

  const previewData = preview.isError ? undefined : preview.data
  const counts = previewData ? getCounts(previewData) : undefined
  const task = latest.data?.task ?? null
  const lastExport: LastLogExportDetails | null =
    task && phase !== 'checking'
      ? {
          task,
          fileUrl: fileUrlForTask(task.task_id),
          onViewProgress: taskInProgress ? () => viewProgress(task) : undefined,
          ...getLastExportDetails(task),
        }
      : null

  return (
    <LogExportFiltersForm
      appName={appName}
      timezone={timezone}
      phase={phase}
      taskInProgress={taskInProgress}
      submitting={createMutation.isPending}
      pendingPreview={preview.isPending || preview.isFetching}
      counts={counts}
      previewDescription={previewDescription}
      latestError={latestError}
      createError={createError}
      lastExport={lastExport}
      onRetryStatus={retryStatus}
      onSubmit={() => {
        markSubmitted()
        createMutation.mutate({
          params,
          body: createBody(counts),
        })
      }}
    >
      {children({ disabled, requiresUpgrade })}
    </LogExportFiltersForm>
  )
}
