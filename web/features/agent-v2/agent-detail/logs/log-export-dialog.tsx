import type { ComponentProps } from 'react'
import type { AgentLogFilters } from './log-filters'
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
import { logDayjs } from '@/features/logs/filters/log-time-range'
import { LogTimeRangePicker } from '@/features/logs/filters/log-time-range-picker'
import { consoleQuery } from '@/service/console'
import { AgentLogSourcePicker } from './components/source-picker'
import { agentLogPeriods, toAgentLogQuery } from './log-filters'

const exportsApi = consoleQuery.agent.byAgentId.logExports
const identityOptionsApi = consoleQuery.agent.byAgentId.logs.identityOptions.get

type AgentLogExportDialogProps = {
  agentId: string
  currentFilters: AgentLogFilters
  sourcePicker: Pick<
    ComponentProps<typeof AgentLogSourcePicker>,
    'groups' | 'isLoading' | 'isError' | 'onRetry'
  >
  identityOptions: LogIdentity[]
  planState: CloudSandboxPlanState
  timezone: string
}

function AgentLogExportFilters({
  agentId,
  currentFilters,
  sourcePicker,
  identityOptions,
  timezone,
  fileUrlForTask,
  onOpenProgress,
}: Omit<AgentLogExportDialogProps, 'planState'> & {
  fileUrlForTask: (taskId: string) => string | undefined
  onOpenProgress: (task: LogExportTaskStatus) => void
}) {
  const { t } = useTranslation(['appLog', 'agentV2'])
  const [selection, setSelection] = useState(currentFilters)
  const [openedAt] = useState(() => Date.now())
  const params = { agent_id: agentId }
  const { data: appName = '' } = useQuery(
    consoleQuery.agent.byAgentId.get.queryOptions({
      input: { params },
      select: (agent) => agent.name,
    }),
  )
  const query = toAgentLogQuery(selection, timezone, openedAt)
  const sourceOptions = sourcePicker.groups.flatMap((group) => group.sources ?? [])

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

  const previewData = preview.isError ? undefined : preview.data
  const counts = previewData?.counts
    ? { rows: previewData.counts.row_count, logs: previewData.counts.log_count }
    : undefined

  const task = latest.isError && latest.data === undefined ? null : (latest.data?.task ?? null)
  let lastExport: LastLogExportDetails | null = null
  if (task && phase !== 'checking') {
    const parsedEnd = task.filters.end ? logDayjs(task.filters.end) : undefined
    const inclusiveEnd =
      parsedEnd && parsedEnd.isValid()
        ? parsedEnd.subtract(1, 'minute').toISOString()
        : task.filters.end
    lastExport = {
      status: task.status,
      fileUrl: fileUrlForTask(task.task_id),
      expiresAt: task.expires_at,
      onViewProgress: taskInProgress ? () => onOpenProgress(task) : undefined,
      start: task.filters.start,
      end: inclusiveEnd,
      sources: task.filters.sources.map(
        (id) => sourceOptions.find((source) => source.id === id)?.app_name ?? id,
      ),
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
      previewDescription={t(($) => $['export.previewAgentDescription'], { ns: 'appLog' })}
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
            identity_labels: selection.identities.length ? selection.identities : undefined,
          },
        })
      }}
    >
      <LogTimeRangePicker
        variant="field"
        value={selection}
        options={agentLogPeriods.map((period) => ({
          value: period,
          label: t(($) => $[`agentDetail.logs.filters.period.${period}`], { ns: 'agentV2' }),
        }))}
        timezone={timezone}
        onChange={({ period, customRange }) =>
          setSelection((previous) => ({ ...previous, period, customRange }))
        }
        disabled={disabled}
      />
      <AgentLogSourcePicker
        {...sourcePicker}
        value={selection.sources}
        onChange={(sources) => setSelection((previous) => ({ ...previous, sources }))}
        disabled={disabled}
        showLabel
      />
      <LogIdentityField
        variant="field"
        identityOptionsApi={identityOptionsApi}
        params={params}
        options={identityOptions}
        value={selection.identities}
        onChange={(identities) => setSelection((previous) => ({ ...previous, identities }))}
        disabled={disabled}
      />
    </LogExportFiltersForm>
  )
}

function AgentLogExportProgress({
  agentId,
  initialTask,
  fileUrl,
  cancellation,
}: {
  agentId: string
  initialTask: LogExportTaskStatus
  fileUrl?: string
  cancellation: LogExportCancellation
}) {
  const params = { agent_id: agentId, task_id: initialTask.task_id }
  const { data: appName = '' } = useQuery(
    consoleQuery.agent.byAgentId.get.queryOptions({
      input: { params: { agent_id: agentId } },
      select: (agent) => agent.name,
    }),
  )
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

export function AgentLogExportDialog(props: AgentLogExportDialogProps) {
  const { t } = useTranslation(['appLog'])
  const dialog = useLogExportDialogState({
    kind: 'agent',
    appId: props.agentId,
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
        <AgentLogExportFilters
          agentId={props.agentId}
          currentFilters={props.currentFilters}
          sourcePicker={props.sourcePicker}
          identityOptions={props.identityOptions}
          timezone={props.timezone}
          fileUrlForTask={dialog.fileUrlForTask}
          onOpenProgress={dialog.openProgress}
        />
      }
      progress={
        progressTask && (
          <AgentLogExportProgress
            agentId={props.agentId}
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
                  params: { agent_id: props.agentId, task_id: progressTask.task_id },
                }),
            }}
          />
        )
      }
    />
  )
}
