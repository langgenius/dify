import type { WorkflowLogFilterOptions, WorkflowLogQuery } from './log-filters'
import type { LogIdentity } from '@/features/logs/filters/log-identity'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LogExportDialog } from '@/features/log-export/dialog'
import { LogFilterSelect } from '@/features/logs/filters/log-filter-select'
import { logIdentityLabels } from '@/features/logs/filters/log-identity'
import { LogIdentityField } from '@/features/logs/filters/log-identity-picker'
import { LogTimeRangePicker } from '@/features/logs/filters/log-time-range-picker'
import { consoleQuery } from '@/service/console'
import { toWorkflowLogFilters } from './log-filters'

const exportsApi = consoleQuery.apps.byAppId.workflowLogExports

export function WorkflowLogExportDialog({
  appId,
  appName,
  currentQueryParams,
  filterOptions,
  identityOptions,
  planState,
  timezone,
}: {
  appId: string
  appName: string
  currentQueryParams: WorkflowLogQuery
  filterOptions: WorkflowLogFilterOptions
  identityOptions: LogIdentity[]
  planState: CloudSandboxPlanState
  timezone: string
}) {
  const { t } = useTranslation(['appLog'])
  const [selection, setSelection] = useState(currentQueryParams)
  const { period, customRange, status, identities } = selection
  const query = toWorkflowLogFilters(
    { period, customRange, status, identities },
    planState,
    timezone,
  )

  return (
    <LogExportDialog
      kind="workflow"
      appId={appId}
      appName={appName}
      planState={planState}
      timezone={timezone}
      exportsApi={exportsApi}
      params={{ app_id: appId }}
      query={query}
      previewDescription={t(($) => $['export.previewWorkflowDescription'], { ns: 'appLog' })}
      onOpen={() => setSelection(currentQueryParams)}
      mapCounts={(preview) =>
        preview?.row_count != null ? { rows: preview.row_count } : undefined
      }
      mapLastExport={(task, fileUrl, onViewProgress) => {
        const latestStatus = task.filters.status
        return {
          status: task.status,
          fileUrl,
          expiresAt: task.expires_at,
          onViewProgress,
          start: task.filters.created_at__after,
          end: task.filters.created_at__before,
          keyword: task.filters.keyword,
          statusLabel: latestStatus
            ? t(($) => $[`status.${latestStatus}`], { ns: 'appLog' })
            : undefined,
          identities: logIdentityLabels(task.filters, task.identity_labels ?? []),
        }
      }}
      buildCreateBody={(counts) => ({
        ...query,
        estimated_rows: counts?.rows,
        identity_labels: identities?.length ? identities : undefined,
      })}
      renderFields={(disabled) => (
        <>
          <LogTimeRangePicker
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
          />
          <LogFilterSelect
            label={t(($) => $['table.header.status'], { ns: 'appLog' })}
            value={status ?? 'all'}
            options={filterOptions.statuses}
            onChange={(nextStatus) =>
              setSelection((previous) => ({ ...previous, status: nextStatus }))
            }
            disabled={disabled}
          />
          <LogIdentityField
            appId={appId}
            options={identityOptions}
            value={identities ?? []}
            onChange={(nextIdentities) =>
              setSelection((previous) => ({ ...previous, identities: nextIdentities }))
            }
            disabled={disabled}
            workflow
            showLabel
          />
        </>
      )}
    />
  )
}
