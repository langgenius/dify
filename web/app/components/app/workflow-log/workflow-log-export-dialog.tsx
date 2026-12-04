import type { RefObject } from 'react'
import type { WorkflowLogFilterOptions, WorkflowLogQuery } from './log-filters'
import type {
  LastLogExportDetails,
  LogExportCounts,
  LogExportSubmission,
} from '@/features/log-export/types'
import type { LogIdentity } from '@/features/logs/filters/log-identity'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import type { consoleClient } from '@/service/console'
import { zWorkflowLogExportCreatePayload } from '@dify/contracts/api/console/apps/zod.gen'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LogExportFiltersForm, LogExportTrigger } from '@/features/log-export/dialog'
import { LogExportProgress } from '@/features/log-export/progress-content'
import {
  logExportLatestQueryConfig,
  logExportPreviewQueryConfig,
  useLogExportCancellation,
  useLogExportCreation,
  useLogExportFileUrl,
  useLogExportFiltersPhase,
  useLogExportOpen,
} from '@/features/log-export/use-log-export'
import { logIdentityLabels } from '@/features/logs/filters/log-identity'
import { LogIdentityField } from '@/features/logs/filters/log-identity-picker'
import { LogSelectField } from '@/features/logs/filters/log-select-field'
import { LogTimeRangePicker } from '@/features/logs/filters/log-time-range-picker'
import { consoleQuery } from '@/service/console'
import { defaultWorkflowLogQueryParams } from './list-query'
import { toWorkflowLogFilters } from './log-filters'

const exportsApi = consoleQuery.apps.byAppId.workflowLogExports
const identityOptionsApi = consoleQuery.apps.byAppId.workflowAppLogs.identityOptions.get
const bodySchema = zWorkflowLogExportCreatePayload.strict()

type LastSubmission = LogExportSubmission<
  Parameters<typeof consoleClient.apps.byAppId.workflowLogExports.post>[0]
>

type WorkflowLogExportDialogProps = {
  appId: string
  appName: string
  currentQueryParams: WorkflowLogQuery
  filterOptions: WorkflowLogFilterOptions
  identityOptions: LogIdentity[]
  planState: CloudSandboxPlanState
  timezone: string
}

function WorkflowLogExportSession({
  appId,
  appName,
  currentQueryParams,
  filterOptions,
  identityOptions,
  planState,
  timezone,
  open,
  onCanceled,
  lastSubmissionRef,
}: WorkflowLogExportDialogProps & {
  open: boolean
  onCanceled: () => void
  lastSubmissionRef: RefObject<LastSubmission | null>
}) {
  const { t } = useTranslation(['appLog'])
  const requiresUpgrade = planState === 'sandbox'
  const [selection, setSelection] = useState<WorkflowLogQuery>(() => ({
    ...currentQueryParams,
    period: defaultWorkflowLogQueryParams.period,
    customRange: undefined,
  }))
  const { period, customRange, status, identities } = selection
  const params = { app_id: appId }
  const fileUrlForTask = useLogExportFileUrl('workflow', appId)
  const cancellation = useLogExportCancellation({
    cancel: exportsApi.byTaskId.cancel.post,
    onCanceled,
  })
  const { createMutation, progressTask, retryForProgress, viewProgress } = useLogExportCreation(
    exportsApi.post,
    lastSubmissionRef,
    { kind: 'workflow', targetId: appId, params, bodySchema },
  )
  const query = toWorkflowLogFilters(
    { period, customRange, status, identities },
    planState,
    timezone,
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
      input: !progressTask && phase === 'selecting' ? { params, query } : skipToken,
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
  const counts: LogExportCounts | undefined =
    previewData?.row_count != null ? { rows: previewData.row_count, rowUnit: 'runs' } : undefined

  const task = latest.data?.task ?? null
  let lastExport: LastLogExportDetails | null = null
  if (task && phase !== 'checking') {
    const latestStatus = task.filters.status
    lastExport = {
      task,
      fileUrl: fileUrlForTask(task.task_id),
      onViewProgress: taskInProgress ? () => viewProgress(task) : undefined,
      start: task.filters.created_at__after,
      end: task.filters.created_at__before,
      keyword: task.filters.keyword,
      statusLabel: latestStatus
        ? t(($) => $[`status.${latestStatus}`], { ns: 'appLog' })
        : undefined,
      identities: logIdentityLabels(task.filters, task.identity_labels ?? []),
    }
  }

  return (
    <LogExportFiltersForm
      appName={appName}
      timezone={timezone}
      phase={phase}
      taskInProgress={taskInProgress}
      submitting={createMutation.isPending}
      pendingPreview={preview.isPending || preview.isFetching}
      counts={counts}
      previewDescription={t(($) => $['export.previewWorkflowDescription'], { ns: 'appLog' })}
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
        clearedPeriod={defaultWorkflowLogQueryParams.period}
        timezone={timezone}
        onChange={({ period: nextPeriod, customRange: nextRange }) =>
          setSelection((previous) => ({
            ...previous,
            period: nextPeriod,
            customRange: nextRange,
          }))
        }
        disabled={disabled}
        allowCustom={filterOptions.allowCustom}
      />
      <LogSelectField
        label={t(($) => $['table.header.status'], { ns: 'appLog' })}
        value={status ?? 'all'}
        clearedValue="all"
        items={filterOptions.statuses}
        onChange={(nextStatus) => setSelection((previous) => ({ ...previous, status: nextStatus }))}
        disabled={disabled}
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

export function WorkflowLogExportDialog(props: WorkflowLogExportDialogProps) {
  const dialog = useLogExportOpen(exportsApi.post.mutationKey())
  const lastSubmissionRef = useRef<LastSubmission | null>(null)

  return (
    <Dialog open={dialog.open} onOpenChange={dialog.onOpenChange}>
      <LogExportTrigger disabled={props.planState === 'pending'} />
      <DialogContent>
        {props.planState !== 'pending' && (
          <WorkflowLogExportSession
            {...props}
            open={dialog.open}
            onCanceled={dialog.close}
            lastSubmissionRef={lastSubmissionRef}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}
