import type { ReactNode, RefObject } from 'react'
import type { ZodType } from 'zod'
import type {
  LastLogExportDetails,
  LogExportKind,
  LogExportLatestTask,
  LogExportProcedures,
  LogExportSubmission,
  LogExportTaskStatus,
} from './types'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import type { LogCounts } from '@/features/logs/log-counts'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { Fragment, useRef, useState } from 'react'
import { currentWorkspaceIdAtom } from '@/context/workspace-state'
import { LogDialogHeader, LogExportFiltersForm } from './dialog'
import { useLogExportDownload } from './download'
import { LogExportProgress } from './progress-content'
import {
  logExportLatestQueryConfig,
  logExportPreviewQueryConfig,
  useLogExportCancellation,
  useLogExportCreation,
  useLogExportFiltersPhase,
} from './use-log-export'

type LastLogExportSummary = Omit<
  LastLogExportDetails,
  'task' | 'onDownload' | 'downloading' | 'onViewProgress'
>

export type LogManagementProps<TParams> = {
  params: TParams
  appName: string
  timezone: string
  open: boolean
  tab: string
  onTabChange: (value: string) => void
  requiresUpgrade: boolean
  submitting: boolean
  titleRef: RefObject<HTMLHeadingElement | null>
  exportContent: ReactNode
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
  lastSubmission,
  onSubmitted,
  exportsApi,
  bodySchema,
  previewQuery,
  previewDescription,
  getCounts,
  getLastExportDetails,
  createBody,
  management,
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
  lastSubmission: LogExportSubmission<{ params: TParams; body: TCreateBody }> | null
  onSubmitted: (submission: LogExportSubmission<{ params: TParams; body: TCreateBody }>) => void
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
  getCounts: (preview: TPreviewData) => LogCounts | undefined
  getLastExportDetails: (task: TLatestTask) => LastLogExportSummary
  createBody: (counts: LogCounts | undefined) => TCreateBody
  management: false | ((props: LogManagementProps<TParams>) => ReactNode)
  children: (state: { disabled: boolean; requiresUpgrade: boolean }) => ReactNode
}) {
  const [tab, setTab] = useState('export')
  const titleRef = useRef<HTMLHeadingElement>(null)
  const exportVisible = !management || tab === 'export'
  const requiresUpgrade = planState === 'sandbox'
  const workspaceId = useAtomValue(currentWorkspaceIdAtom) || undefined
  const { download, pending: downloading } = useLogExportDownload()
  const cancellation = useLogExportCancellation({
    cancel: exportsApi.byTaskId.cancel.post,
    onCanceled,
  })
  const { createMutation, progressTask, retryForProgress, viewProgress } = useLogExportCreation(
    exportsApi.post,
    {
      kind,
      targetId,
      params,
      bodySchema,
      timezone: submissionTimezone,
      lastSubmission,
      onSubmitted,
    },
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

  const previewData = preview.isError ? undefined : preview.data
  const counts = previewData ? getCounts(previewData) : undefined
  const task = latest.data?.task ?? null
  const lastExport: LastLogExportDetails | null =
    task && phase !== 'checking'
      ? {
          task,
          onDownload: workspaceId
            ? () => {
                void download({ kind, workspaceId, appId: targetId, taskId: task.task_id })
              }
            : undefined,
          downloading,
          onViewProgress: taskInProgress ? () => viewProgress(task) : undefined,
          ...getLastExportDetails(task),
        }
      : null

  const progress = planState === 'unrestricted' ? progressTask : null
  const exportContent = progress ? (
    <LogExportProgress
      key={progress.task_id}
      kind={kind}
      targetId={targetId}
      workspaceId={workspaceId}
      open={open && exportVisible}
      byTaskId={exportsApi.byTaskId}
      params={{ ...params, task_id: progress.task_id }}
      initialTask={progress}
      cancellation={cancellation}
      retryExport={retryForProgress(
        markSubmitted,
        exportsApi.latest.get.queryKey({ input: { params } }),
      )}
    />
  ) : (
    <LogExportFiltersForm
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

  return (
    <>
      <LogDialogHeader
        titleRef={titleRef}
        appName={appName}
        canDelete={Boolean(management)}
        submitting={createMutation.isPending}
        progressTaskId={progress?.task_id}
      />
      {management ? (
        <Fragment key={`${workspaceId}:${kind}:${targetId}:${timezone}`}>
          {management({
            params,
            appName,
            timezone,
            tab,
            onTabChange: setTab,
            open,
            requiresUpgrade,
            submitting: createMutation.isPending,
            titleRef,
            exportContent,
          })}
        </Fragment>
      ) : (
        exportContent
      )}
    </>
  )
}
