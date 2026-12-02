import type { ComponentProps } from 'react'
import type { AgentLogFilters } from './log-filters'
import type { LogIdentity } from '@/features/logs/filters/log-identity'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LogExportDialog } from '@/features/log-export/dialog'
import { logIdentityLabels } from '@/features/logs/filters/log-identity'
import { LogIdentityField } from '@/features/logs/filters/log-identity-picker'
import { logDayjs } from '@/features/logs/filters/log-time-range'
import { LogTimeRangePicker } from '@/features/logs/filters/log-time-range-picker'
import { consoleQuery } from '@/service/console'
import { AgentLogSourcePicker } from './components/source-picker'
import { agentLogPeriods, toAgentLogQuery } from './log-filters'

const exportsApi = consoleQuery.agent.byAgentId.logExports
const identityOptionsApi = consoleQuery.agent.byAgentId.logs.identityOptions.get

export function AgentLogExportDialog({
  agentId,
  currentFilters,
  sourcePicker,
  identityOptions,
  planState,
  timezone,
}: {
  agentId: string
  currentFilters: AgentLogFilters
  sourcePicker: Pick<
    ComponentProps<typeof AgentLogSourcePicker>,
    'groups' | 'isLoading' | 'isError' | 'onRetry'
  >
  identityOptions: LogIdentity[]
  planState: CloudSandboxPlanState
  timezone: string
}) {
  const { t } = useTranslation(['appLog', 'agentV2'])
  const [selection, setSelection] = useState(currentFilters)
  const [openedAt, setOpenedAt] = useState(() => Date.now())
  const params = { agent_id: agentId }
  const { data: name } = useQuery(
    consoleQuery.agent.byAgentId.get.queryOptions({
      input: { params },
      select: (agent) => agent.name,
    }),
  )
  const query = toAgentLogQuery(selection, timezone, openedAt)
  const sourceOptions = sourcePicker.groups.flatMap((group) => group.sources ?? [])

  return (
    <LogExportDialog
      kind="agent"
      appId={agentId}
      appName={name ?? ''}
      planState={planState}
      timezone={timezone}
      exportsApi={exportsApi}
      params={params}
      query={query}
      previewDescription={t(($) => $['export.previewAgentDescription'], { ns: 'appLog' })}
      onOpen={() => {
        setSelection(currentFilters)
        setOpenedAt(Date.now())
      }}
      mapCounts={(preview) =>
        preview?.counts
          ? { rows: preview.counts.row_count, logs: preview.counts.log_count }
          : undefined
      }
      mapLastExport={(task, fileUrl, onViewProgress) => {
        const parsedEnd = task.filters.end ? logDayjs(task.filters.end) : undefined
        const inclusiveEnd =
          parsedEnd && parsedEnd.isValid()
            ? parsedEnd.subtract(1, 'minute').toISOString()
            : task.filters.end
        return {
          status: task.status,
          fileUrl,
          expiresAt: task.expires_at,
          onViewProgress,
          start: task.filters.start,
          end: inclusiveEnd,
          sources: task.filters.sources.map(
            (id) => sourceOptions.find((source) => source.id === id)?.app_name ?? id,
          ),
          identities: logIdentityLabels(task.filters, task.identity_labels ?? []),
        }
      }}
      buildCreateBody={(counts) => ({
        ...query,
        estimated_rows: counts?.rows,
        identity_labels: selection.identities.length ? selection.identities : undefined,
      })}
      renderFields={(disabled) => (
        <>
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
        </>
      )}
    />
  )
}
