import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { RefObject } from 'react'
import type { LogFilterOptions, QueryParam } from './log-filters'
import type {
  LastLogExportDetails,
  LogExportCounts,
  LogExportSubmission,
} from '@/features/log-export/types'
import type { LogIdentity } from '@/features/logs/filters/log-identity'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import type { consoleClient } from '@/service/console'
import { zConversationLogExportCreatePayload } from '@dify/contracts/api/console/apps/zod.gen'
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
import { defaultLogQueryParams } from './list-query'
import { toLogFilters } from './log-filters'

const exportsApi = consoleQuery.apps.byAppId.conversationLogExports
const identityOptionsApi = consoleQuery.apps.byAppId.chatConversations.identityOptions.get
const bodySchema = zConversationLogExportCreatePayload.strict()

type LastSubmission = LogExportSubmission<
  Parameters<typeof consoleClient.apps.byAppId.conversationLogExports.post>[0]
>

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

function ConversationLogExportSession({
  appId,
  appName,
  appMode,
  currentQueryParams,
  filterOptions,
  identityOptions,
  planState,
  timezone,
  open,
  onCanceled,
  lastSubmissionRef,
}: ConversationLogExportDialogProps & {
  open: boolean
  onCanceled: () => void
  lastSubmissionRef: RefObject<LastSubmission | null>
}) {
  const { t } = useTranslation(['appLog'])
  const requiresUpgrade = planState === 'sandbox'
  const [selection, setSelection] = useState<QueryParam>(() => ({
    ...currentQueryParams,
    period: defaultLogQueryParams.period,
    customRange: undefined,
  }))
  const { period, customRange, annotation_status, identities, sort_by } = selection
  const params = { app_id: appId }
  const fileUrlForTask = useLogExportFileUrl('conversation', appId)
  const cancellation = useLogExportCancellation({
    cancel: exportsApi.byTaskId.cancel.post,
    onCanceled,
  })
  const { createMutation, progressTask, retryForProgress, viewProgress } = useLogExportCreation(
    exportsApi.post,
    lastSubmissionRef,
    { kind: 'conversation', targetId: appId, params, bodySchema, timezone },
  )
  const query = toLogFilters(
    { period, customRange, annotation_status, identities, sort_by },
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

  const completion = appMode === 'completion'
  const description = completion
    ? 'export.previewCompletionDescription'
    : appMode === 'advanced-chat'
      ? 'export.previewChatflowDescription'
      : 'export.previewConversationDescription'

  const previewData = preview.isError ? undefined : preview.data
  const counts: LogExportCounts | undefined = previewData?.counts
    ? {
        rows: previewData.counts.message_count,
        rowUnit: completion ? 'messages' : undefined,
        conversations: completion ? undefined : previewData.counts.conversation_count,
      }
    : undefined

  const task = latest.data?.task ?? null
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
      task,
      fileUrl: fileUrlForTask(task.task_id),
      onViewProgress: taskInProgress ? () => viewProgress(task) : undefined,
      start: task.filters.start,
      end: task.filters.end,
      keyword: task.filters.keyword,
      statusLabel,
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
        clearedPeriod={defaultLogQueryParams.period}
        onChange={(timeRange) => setSelection((previous) => ({ ...previous, ...timeRange }))}
        timezone={timezone}
        disabled={disabled}
        allowCustom={filterOptions.allowCustom}
      />
      <LogSelectField
        label={t(($) => $['export.annotationStatus'], { ns: 'appLog' })}
        value={annotation_status ?? 'all'}
        clearedValue="all"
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

export function ConversationLogExportDialog(props: ConversationLogExportDialogProps) {
  const dialog = useLogExportOpen(exportsApi.post.mutationKey())
  const lastSubmissionRef = useRef<LastSubmission | null>(null)

  return (
    <Dialog open={dialog.open} onOpenChange={dialog.onOpenChange}>
      <LogExportTrigger disabled={props.planState === 'pending'} />
      <DialogContent>
        {props.planState !== 'pending' && (
          <ConversationLogExportSession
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
