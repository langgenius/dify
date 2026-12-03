import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { LogFilterOptions, QueryParam } from './log-filters'
import type {
  LastLogExportDetails,
  LogExportCancellation,
  LogExportTaskStatus,
} from '@/features/log-export/types'
import type { LogIdentity } from '@/features/logs/filters/log-identity'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import { skipToken, useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { LogExportDialogRoot, LogExportFiltersForm } from '@/features/log-export/dialog'
import { LogExportProgressContent } from '@/features/log-export/progress-content'
import {
  logExportLatestQueryConfig,
  logExportPreviewQueryConfig,
  retryLogExportTransientOnce,
  useLogExportDialogState,
  useLogExportEmailNotification,
  useLogExportFiltersPhase,
  useLogExportProgressRefetchInterval,
} from '@/features/log-export/use-log-export'
import { logIdentityLabels } from '@/features/logs/filters/log-identity'
import { LogIdentityField } from '@/features/logs/filters/log-identity-picker'
import { LogSelectField } from '@/features/logs/filters/log-select-field'
import { LogTimeRangePicker } from '@/features/logs/filters/log-time-range-picker'
import { consoleQuery } from '@/service/console'
import { toLogFilters } from './log-filters'

const exportsApi = consoleQuery.apps.byAppId.conversationLogExports
const identityOptionsApi = consoleQuery.apps.byAppId.chatConversations.identityOptions.get

type ConversationLogExportDialogProps = {
  appId: string
  appName: string
  appMode: AppDetailWithSite['mode']
  currentQueryParams: QueryParam
  filterOptions: LogFilterOptions
  identityOptions: LogIdentity[]
  planState: CloudSandboxPlanState
  timezone: string
}

function ConversationLogExportFilters({
  appId,
  appName,
  appMode,
  currentQueryParams,
  filterOptions,
  identityOptions,
  planState,
  timezone,
  fileUrlForTask,
  onOpenProgress,
}: ConversationLogExportDialogProps & {
  fileUrlForTask: (taskId: string) => string | undefined
  onOpenProgress: (task: LogExportTaskStatus) => void
}) {
  const { t } = useTranslation(['appLog'])
  const [selection, setSelection] = useState(currentQueryParams)
  const { period, customRange, annotation_status, identities, sort_by } = selection
  const params = { app_id: appId }
  const query = toLogFilters(
    { period, customRange, annotation_status, identities, sort_by },
    planState,
    timezone,
  )

  const latest = useQuery(
    exportsApi.latest.get.queryOptions({
      input: { params },
      ...logExportLatestQueryConfig,
    }),
  )
  const createMutation = useMutation(
    exportsApi.post.mutationOptions({
      meta: { errorToast: false },
      onSuccess: onOpenProgress,
    }),
  )
  const { phase, taskInProgress, latestError, createError, markSubmitted, retryStatus } =
    useLogExportFiltersPhase({
      latest,
      submitting: createMutation.isPending,
      createError: createMutation.error,
    })
  const preview = useQuery(
    exportsApi.preview.get.queryOptions({
      input: phase === 'selecting' ? { params, query } : skipToken,
      ...logExportPreviewQueryConfig,
    }),
  )

  const completion = appMode === 'completion'
  const description = completion
    ? 'export.previewCompletionDescription'
    : appMode === 'advanced-chat'
      ? 'export.previewChatflowDescription'
      : 'export.previewConversationDescription'

  const previewData = preview.isError ? undefined : preview.data
  const counts = previewData?.counts
    ? {
        rows: previewData.counts.message_count,
        conversations: completion ? undefined : previewData.counts.conversation_count,
      }
    : undefined

  const task = latest.isError && latest.data === undefined ? null : (latest.data?.task ?? null)
  let lastExport: LastLogExportDetails | null = null
  if (task && phase !== 'checking') {
    const status = task.filters.annotation_status
    const statusLabel =
      status === 'annotated'
        ? t(($) => $['export.annotated'], { ns: 'appLog' })
        : status === 'not_annotated'
          ? t(($) => $['filter.annotation.not_annotated'], { ns: 'appLog' })
          : undefined
    lastExport = {
      status: task.status,
      fileUrl: fileUrlForTask(task.task_id),
      expiresAt: task.expires_at,
      onViewProgress: taskInProgress ? () => onOpenProgress(task) : undefined,
      start: task.filters.start,
      end: task.filters.end,
      keyword: task.filters.keyword,
      statusLabel,
      identities: logIdentityLabels(task.filters, task.identity_labels ?? []),
    }
  }

  const disabled = phase !== 'selecting'

  return (
    <LogExportFiltersForm
      appName={appName}
      timezone={timezone}
      phase={phase}
      taskInProgress={taskInProgress}
      submitting={createMutation.isPending}
      pendingPreview={preview.isPending || preview.isPlaceholderData || preview.isFetching}
      counts={counts}
      previewDescription={t(($) => $[description], { ns: 'appLog' })}
      latestError={latestError}
      createError={createError}
      lastExport={lastExport}
      onRetryStatus={retryStatus}
      onSubmit={() => {
        markSubmitted()
        createMutation.mutate({
          params,
          body: {
            ...query,
            estimated_rows: counts?.rows,
            identity_labels: identities?.length ? identities : undefined,
          },
        })
      }}
    >
      <LogTimeRangePicker
        variant="field"
        value={selection}
        options={filterOptions.periods}
        onChange={(timeRange) => setSelection((previous) => ({ ...previous, ...timeRange }))}
        timezone={timezone}
        disabled={disabled}
      />
      <LogSelectField
        label={t(($) => $['table.header.status'], { ns: 'appLog' })}
        value={annotation_status ?? 'all'}
        items={filterOptions.annotations}
        onChange={(nextStatus) =>
          setSelection((previous) => ({ ...previous, annotation_status: nextStatus }))
        }
        disabled={disabled || !filterOptions.hasAnnotationCount}
      />
      <LogIdentityField
        variant="field"
        identityOptionsApi={identityOptionsApi}
        params={params}
        options={identityOptions}
        value={identities ?? []}
        onChange={(nextIdentities) =>
          setSelection((previous) => ({ ...previous, identities: nextIdentities }))
        }
        disabled={disabled}
      />
    </LogExportFiltersForm>
  )
}

function ConversationLogExportProgress({
  appId,
  appName,
  initialTask,
  fileUrl,
  cancellation,
}: {
  appId: string
  appName: string
  initialTask: LogExportTaskStatus
  fileUrl?: string
  cancellation: LogExportCancellation
}) {
  const params = { app_id: appId, task_id: initialTask.task_id }
  const refetchInterval = useLogExportProgressRefetchInterval()
  const statusQuery = useQuery(
    exportsApi.byTaskId.get.queryOptions({
      input: { params },
      meta: { errorToast: false },
      placeholderData: initialTask,
      staleTime: 0,
      retry: retryLogExportTransientOnce,
      refetchOnWindowFocus: false,
      refetchInterval,
    }),
  )
  const emailMutation = useMutation(
    exportsApi.byTaskId.put.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const emailNotification = useLogExportEmailNotification({
    task: statusQuery.data,
    isPlaceholderData: statusQuery.isPlaceholderData,
    taskId: initialTask.task_id,
    emailMutation,
    onChange: (enabled) => emailMutation.mutate({ params, body: { enabled } }),
  })

  return (
    <LogExportProgressContent
      appName={appName}
      task={statusQuery.data}
      statusError={statusQuery.isError ? statusQuery.error : null}
      fileUrl={fileUrl}
      emailNotification={emailNotification}
      cancellation={cancellation}
      onRetry={() => {
        void statusQuery.refetch()
      }}
    />
  )
}

export function ConversationLogExportDialog(props: ConversationLogExportDialogProps) {
  const { t } = useTranslation(['appLog'])
  const dialog = useLogExportDialogState({
    kind: 'conversation',
    appId: props.appId,
    createMutationKey: exportsApi.post.mutationKey(),
  })
  const cancelMutation = useMutation(
    exportsApi.byTaskId.cancel.post.mutationOptions({
      meta: { errorToast: false },
      onSuccess: (_task, { params }) => {
        dialog.closeCanceledTask(params.task_id)
        toast.success(t(($) => $['export.canceled'], { ns: 'appLog' }))
      },
    }),
  )

  const progressTask = dialog.progressTask

  return (
    <LogExportDialogRoot
      state={dialog}
      planState={props.planState}
      onOpen={cancelMutation.reset}
      filters={
        <ConversationLogExportFilters
          {...props}
          fileUrlForTask={dialog.fileUrlForTask}
          onOpenProgress={dialog.openProgress}
        />
      }
      progress={
        progressTask && (
          <ConversationLogExportProgress
            appId={props.appId}
            appName={props.appName}
            initialTask={progressTask}
            fileUrl={dialog.fileUrlForTask(progressTask.task_id)}
            cancellation={{
              pending:
                cancelMutation.variables?.params.task_id === progressTask.task_id &&
                cancelMutation.isPending,
              error:
                cancelMutation.variables?.params.task_id === progressTask.task_id &&
                cancelMutation.isError
                  ? cancelMutation.error
                  : null,
              onCancel: () =>
                cancelMutation.mutate({
                  params: { app_id: props.appId, task_id: progressTask.task_id },
                }),
            }}
          />
        )
      }
    />
  )
}
