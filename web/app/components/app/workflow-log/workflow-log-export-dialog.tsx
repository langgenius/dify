import type { RefObject } from 'react'
import type { WorkflowLogFilterOptions, WorkflowLogQuery } from './log-filters'
import type { LogExportSubmission } from '@/features/log-export/types'
import type { LogIdentity } from '@/features/logs/filters/log-identity'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import type { consoleClient } from '@/service/console'
import { zWorkflowLogExportCreatePayload } from '@dify/contracts/api/console/apps/zod.gen'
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
import { defaultWorkflowLogQueryParams } from './list-query'
import { toWorkflowLogFilters } from './log-filters'

const exportsApi = consoleQuery.apps.byAppId.workflowLogExports
const identityOptionsApi = consoleQuery.apps.byAppId.workflowAppLogs.identityOptions.get
const bodySchema = zWorkflowLogExportCreatePayload.strict()

type CreateInput = Parameters<typeof consoleClient.apps.byAppId.workflowLogExports.post>[0]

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
  lastSubmissionRef: RefObject<LogExportSubmission<CreateInput> | null>
}) {
  const { t } = useTranslation(['appLog'])
  const [selection, setSelection] = useState<WorkflowLogQuery>(currentQueryParams)
  const { period, customRange, status, identities } = selection
  const params = { app_id: appId }
  const query = toWorkflowLogFilters(
    { period, customRange, status, identities },
    planState,
    timezone,
  )

  return (
    <LogExportSession
      kind="workflow"
      targetId={appId}
      params={params}
      appName={appName}
      timezone={timezone}
      planState={planState}
      open={open}
      onCanceled={onCanceled}
      lastSubmissionRef={lastSubmissionRef}
      exportsApi={exportsApi}
      bodySchema={bodySchema}
      previewQuery={query}
      previewDescription={t(($) => $['export.previewWorkflowDescription'], { ns: 'appLog' })}
      getCounts={(preview) =>
        preview.row_count != null ? { rows: preview.row_count, rowUnit: 'runs' } : undefined
      }
      getLastExportDetails={(task) => {
        const latestStatus = task.filters.status
        return {
          start: task.filters.created_at__after,
          end: task.filters.created_at__before,
          keyword: task.filters.keyword,
          statusLabel: latestStatus
            ? t(($) => $[`status.${latestStatus}`], { ns: 'appLog' })
            : undefined,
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
            onChange={(nextStatus) =>
              setSelection((previous) => ({ ...previous, status: nextStatus }))
            }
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
        </>
      )}
    </LogExportSession>
  )
}

export function WorkflowLogExportDialog(props: WorkflowLogExportDialogProps) {
  const dialog = useLogExportOpen(exportsApi.post.mutationKey())
  const lastSubmissionRef = useRef<LogExportSubmission<CreateInput> | null>(null)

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
