import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { RefObject } from 'react'
import type { LogFilterOptions, QueryParam } from './log-filters'
import type { LogExportSubmission } from '@/features/log-export/types'
import type { LogIdentity } from '@/features/logs/filters/log-identity'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import type { consoleClient } from '@/service/console'
import { zConversationLogExportCreatePayload } from '@dify/contracts/api/console/apps/zod.gen'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LogExportTrigger } from '@/features/log-export/dialog'
import { LogExportSession } from '@/features/log-export/session'
import { useLogExportOpen } from '@/features/log-export/use-log-export'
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

type CreateInput = Parameters<typeof consoleClient.apps.byAppId.conversationLogExports.post>[0]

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
  lastSubmissionRef: RefObject<LogExportSubmission<CreateInput> | null>
}) {
  const { t } = useTranslation(['appLog'])
  const [selection, setSelection] = useState<QueryParam>(currentQueryParams)
  const { period, customRange, annotation_status, identities, sort_by } = selection
  const params = { app_id: appId }
  const query = toLogFilters(
    { period, customRange, annotation_status, identities, sort_by },
    planState,
    timezone,
  )
  const completion = appMode === 'completion'
  const description = completion
    ? 'export.previewCompletionDescription'
    : appMode === 'advanced-chat'
      ? 'export.previewChatflowDescription'
      : 'export.previewConversationDescription'

  return (
    <LogExportSession
      kind="conversation"
      targetId={appId}
      params={params}
      appName={appName}
      timezone={timezone}
      submissionTimezone={timezone}
      planState={planState}
      open={open}
      onCanceled={onCanceled}
      lastSubmissionRef={lastSubmissionRef}
      exportsApi={exportsApi}
      bodySchema={bodySchema}
      previewQuery={query}
      previewDescription={t(($) => $[description], { ns: 'appLog' })}
      getCounts={(preview) =>
        preview.counts
          ? {
              rows: preview.counts.message_count,
              rowUnit: completion ? 'messages' : undefined,
              conversations: completion ? undefined : preview.counts.conversation_count,
            }
          : undefined
      }
      getLastExportDetails={(task) => {
        const status = task.filters.annotation_status
        const statusLabel =
          status === 'annotated'
            ? t(($) => $['export.annotated'], { ns: 'appLog' })
            : status === 'not_annotated'
              ? t(($) => $['filter.annotation.not_annotated'], { ns: 'appLog' })
              : undefined
        return {
          start: task.filters.start,
          end: task.filters.end,
          keyword: task.filters.keyword,
          statusLabel,
          identities: logIdentityLabels(task.filters, task.identity_labels ?? []),
        }
      }}
      createBody={(counts) => ({
        ...query,
        estimated_rows: counts?.rows,
        identity_labels: identities?.length ? identities : undefined,
      })}
    >
      {({ disabled }) => (
        <>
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
        </>
      )}
    </LogExportSession>
  )
}

export function ConversationLogExportDialog(props: ConversationLogExportDialogProps) {
  const dialog = useLogExportOpen(exportsApi.post.mutationKey())
  const lastSubmissionRef = useRef<LogExportSubmission<CreateInput> | null>(null)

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
