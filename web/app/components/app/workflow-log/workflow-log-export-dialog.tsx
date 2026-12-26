import type { LogExportIdentityLabel } from '@dify/contracts/api/console/apps/types.gen'
import type { WorkflowLogFilterOptions, WorkflowLogQuery } from './log-filters'
import type { LogExportSubmission } from '@/features/log-export/types'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import type { consoleClient } from '@/service/console'
import { zWorkflowLogExportCreatePayload } from '@dify/contracts/api/console/apps/zod.gen'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { Field } from '@langgenius/dify-ui/field'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LogDeletionPanel } from '@/features/log-deletion/filters'
import { LogExportTrigger } from '@/features/log-export/dialog'
import { LogExportSession } from '@/features/log-export/session'
import { useLogExportOpen } from '@/features/log-export/use-log-export'
import { logIdentityLabels } from '@/features/logs/filters/log-identity'
import { LogIdentityField } from '@/features/logs/filters/log-identity-picker'
import { LogSelectField } from '@/features/logs/filters/log-select-field'
import { LogTimeRangePicker } from '@/features/logs/filters/log-time-range-picker'
import { consoleQuery } from '@/service/console'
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
  identityOptions: LogExportIdentityLabel[]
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
  canDelete,
  open,
  onCanceled,
  lastSubmission,
  onSubmitted,
}: WorkflowLogExportDialogProps & {
  canDelete: boolean
  open: boolean
  onCanceled: () => void
  lastSubmission: LogExportSubmission<CreateInput> | null
  onSubmitted: (submission: LogExportSubmission<CreateInput>) => void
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
      lastSubmission={lastSubmission}
      onSubmitted={onSubmitted}
      deletion={
        canDelete &&
        ((active) => (
          <LogDeletionPanel
            active={active}
            initial={{
              kind: 'workflow',
              period: currentQueryParams.period,
              customRange: currentQueryParams.customRange,
              identities: currentQueryParams.identities,
              status: currentQueryParams.status,
            }}
            periods={filterOptions.periods}
            timezone={timezone}
            params={params}
            identityOptionsApi={identityOptionsApi}
            options={identityOptions}
          />
        ))
      }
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
            items={filterOptions.statuses}
            onChange={(nextStatus) =>
              setSelection((previous) => ({ ...previous, status: nextStatus }))
            }
            disabled={disabled}
          />
          <Field disabled={disabled}>
            <LogIdentityField
              variant="field"
              identityOptionsApi={identityOptionsApi}
              params={params}
              options={identityOptions}
              value={identities ?? []}
              onValueChange={(nextIdentities) =>
                setSelection((previous) => ({ ...previous, identities: nextIdentities }))
              }
            />
          </Field>
        </>
      )}
    </LogExportSession>
  )
}

export function WorkflowLogExportDialog(props: WorkflowLogExportDialogProps) {
  const dialog = useLogExportOpen(exportsApi.post.mutationKey())
  const [lastSubmission, setLastSubmission] = useState<LogExportSubmission<CreateInput> | null>(
    null,
  )

  return (
    <Dialog open={dialog.open} onOpenChange={dialog.onOpenChange}>
      <LogExportTrigger canDelete={dialog.canDelete} disabled={props.planState === 'pending'} />
      <DialogContent>
        {props.planState !== 'pending' && (
          <WorkflowLogExportSession
            {...props}
            canDelete={dialog.canDelete}
            open={dialog.open}
            onCanceled={dialog.close}
            lastSubmission={lastSubmission}
            onSubmitted={setLastSubmission}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}
