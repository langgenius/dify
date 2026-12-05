import type { ComponentProps, RefObject } from 'react'
import type { AgentLogFilters } from './log-filters'
import type { LastLogExportDetails, LogExportSubmission } from '@/features/log-export/types'
import type { LogIdentity } from '@/features/logs/filters/log-identity'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import type { consoleClient } from '@/service/console'
import { zAgentLogExportCreatePayload } from '@dify/contracts/api/console/agent/zod.gen'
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
import { logDayjs } from '@/features/logs/filters/log-time-range'
import { LogTimeRangePicker } from '@/features/logs/filters/log-time-range-picker'
import { consoleQuery } from '@/service/console'
import { AgentLogSourcePicker } from './components/source-picker'
import { agentLogPeriods, defaultAgentLogFilters, toAgentLogQuery } from './log-filters'

const exportsApi = consoleQuery.agent.byAgentId.logExports
const identityOptionsApi = consoleQuery.agent.byAgentId.logs.identityOptions.get
const bodySchema = zAgentLogExportCreatePayload.strict()

type LastSubmission = LogExportSubmission<
  Parameters<typeof consoleClient.agent.byAgentId.logExports.post>[0]
>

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

function AgentLogExportSession({
  agentId,
  currentFilters,
  sourcePicker,
  identityOptions,
  planState,
  timezone,
  open,
  onCanceled,
  lastSubmissionRef,
}: AgentLogExportDialogProps & {
  open: boolean
  onCanceled: () => void
  lastSubmissionRef: RefObject<LastSubmission | null>
}) {
  const { t } = useTranslation(['appLog', 'agentV2'])
  const requiresUpgrade = planState === 'sandbox'
  const [selection, setSelection] = useState<AgentLogFilters>(() => ({
    ...currentFilters,
    period: defaultAgentLogFilters.period,
    customRange: undefined,
  }))
  const [openedAt] = useState(() => Date.now())
  const params = { agent_id: agentId }
  const { data: appName = '' } = useQuery(
    consoleQuery.agent.byAgentId.get.queryOptions({
      input: { params },
      select: (agent) => agent.name,
    }),
  )
  const fileUrlForTask = useLogExportFileUrl('agent', agentId)
  const cancellation = useLogExportCancellation({
    cancel: exportsApi.byTaskId.cancel.post,
    onCanceled,
  })
  const { createMutation, progressTask, retryForProgress, viewProgress } = useLogExportCreation(
    exportsApi.post,
    lastSubmissionRef,
    { kind: 'agent', targetId: agentId, params, bodySchema, timezone },
  )
  const query = toAgentLogQuery(selection, timezone, openedAt)
  const sourceOptions = sourcePicker.groups.flatMap((group) => group.sources ?? [])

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
  const counts = previewData?.counts
    ? { rows: previewData.counts.row_count, logs: previewData.counts.log_count }
    : undefined

  const task = latest.data?.task ?? null
  let lastExport: LastLogExportDetails | null = null
  if (task && phase !== 'checking') {
    const parsedEnd = task.filters.end ? logDayjs(task.filters.end) : undefined
    const inclusiveEnd =
      parsedEnd && parsedEnd.isValid()
        ? parsedEnd.subtract(1, 'minute').toISOString()
        : task.filters.end
    lastExport = {
      task,
      fileUrl: fileUrlForTask(task.task_id),
      onViewProgress: taskInProgress ? () => viewProgress(task) : undefined,
      start: task.filters.start,
      end: inclusiveEnd,
      sources: task.filters.sources.map(
        (id) => sourceOptions.find((source) => source.id === id)?.app_name ?? id,
      ),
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
            ...toAgentLogQuery(selection, timezone),
            estimated_rows: counts?.rows,
            identity_labels: selection.identities.length ? selection.identities : undefined,
          },
        })
      }}
    >
      <LogTimeRangePicker
        variant="field"
        value={selection}
        clearedPeriod={defaultAgentLogFilters.period}
        options={agentLogPeriods.map((period) => ({
          value: period,
          label: t(($) => $[`agentDetail.logs.filters.period.${period}`], { ns: 'agentV2' }),
        }))}
        timezone={timezone}
        onChange={({ period, customRange }) =>
          setSelection((previous) => ({ ...previous, period, customRange }))
        }
        disabled={disabled}
        allowCustom={!requiresUpgrade}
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

export function AgentLogExportDialog(props: AgentLogExportDialogProps) {
  const dialog = useLogExportOpen(exportsApi.post.mutationKey())
  const lastSubmissionRef = useRef<LastSubmission | null>(null)

  return (
    <Dialog open={dialog.open} onOpenChange={dialog.onOpenChange}>
      <LogExportTrigger disabled={props.planState === 'pending'} />
      <DialogContent>
        {props.planState !== 'pending' && (
          <AgentLogExportSession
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
