import type { ComponentProps, RefObject } from 'react'
import type { AgentLogFilters } from './log-filters'
import type { LogExportSubmission } from '@/features/log-export/types'
import type { LogIdentity } from '@/features/logs/filters/log-identity'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import type { consoleClient } from '@/service/console'
import { zAgentLogExportCreatePayload } from '@dify/contracts/api/console/agent/zod.gen'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { useQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LogExportTrigger } from '@/features/log-export/dialog'
import { LogExportSession } from '@/features/log-export/session'
import { useLogExportOpen } from '@/features/log-export/use-log-export'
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

type CreateInput = Parameters<typeof consoleClient.agent.byAgentId.logExports.post>[0]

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
  lastSubmissionRef: RefObject<LogExportSubmission<CreateInput> | null>
}) {
  const { t } = useTranslation(['appLog', 'agentV2'])
  const [selection, setSelection] = useState<AgentLogFilters>(currentFilters)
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

  return (
    <LogExportSession
      kind="agent"
      targetId={agentId}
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
      previewDescription={t(($) => $['export.previewAgentDescription'], { ns: 'appLog' })}
      getCounts={(preview) =>
        preview.counts
          ? { rows: preview.counts.row_count, logs: preview.counts.log_count }
          : undefined
      }
      getLastExportDetails={(task) => {
        const parsedEnd = task.filters.end ? logDayjs(task.filters.end) : undefined
        const inclusiveEnd =
          parsedEnd && parsedEnd.isValid()
            ? parsedEnd.subtract(1, 'minute').toISOString()
            : task.filters.end
        return {
          start: task.filters.start,
          end: inclusiveEnd,
          sources: task.filters.sources.map(
            (id) => sourceOptions.find((source) => source.id === id)?.app_name ?? id,
          ),
          identities: logIdentityLabels(task.filters, task.identity_labels ?? []),
        }
      }}
      createBody={(counts) => ({
        ...toAgentLogQuery(selection, timezone),
        estimated_rows: counts?.rows,
        identity_labels: selection.identities.length ? selection.identities : undefined,
      })}
    >
      {({ disabled, requiresUpgrade }) => (
        <>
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
        </>
      )}
    </LogExportSession>
  )
}

export function AgentLogExportDialog(props: AgentLogExportDialogProps) {
  const dialog = useLogExportOpen(exportsApi.post.mutationKey())
  const lastSubmissionRef = useRef<LogExportSubmission<CreateInput> | null>(null)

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
