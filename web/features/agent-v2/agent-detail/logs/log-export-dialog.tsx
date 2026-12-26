import type { LogExportIdentityLabel } from '@dify/contracts/api/console/agent/types.gen'
import type { AgentLogSourcePickerProps } from './components/source-picker'
import type { AgentLogFilters } from './log-filters'
import type { LogExportSubmission } from '@/features/log-export/types'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import type { consoleClient } from '@/service/console'
import { zAgentLogExportCreatePayload } from '@dify/contracts/api/console/agent/zod.gen'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { Field } from '@langgenius/dify-ui/field'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LogDeletionPanel } from '@/features/log-deletion/filters'
import { LogExportTrigger } from '@/features/log-export/dialog'
import { LogExportSession } from '@/features/log-export/session'
import { useLogExportOpen } from '@/features/log-export/use-log-export'
import { inclusiveAgentLogEnd } from '@/features/log-export/utils'
import { logIdentityLabels } from '@/features/logs/filters/log-identity'
import { LogIdentityField } from '@/features/logs/filters/log-identity-picker'
import { LogTimeRangePicker } from '@/features/logs/filters/log-time-range-picker'
import { consoleQuery } from '@/service/console'
import { AgentLogSourcePicker } from './components/source-picker'
import { agentLogPeriods, toAgentLogQuery } from './log-filters'

const exportsApi = consoleQuery.agent.byAgentId.logExports
const identityOptionsApi = consoleQuery.agent.byAgentId.logs.identityOptions.get
const bodySchema = zAgentLogExportCreatePayload.strict()

type CreateInput = Parameters<typeof consoleClient.agent.byAgentId.logExports.post>[0]

type AgentLogExportDialogProps = {
  agentId: string
  currentFilters: AgentLogFilters
  sourcePicker: Pick<AgentLogSourcePickerProps, 'groups' | 'isLoading' | 'isError' | 'onRetry'>
  identityOptions: LogExportIdentityLabel[]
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
  canDelete,
  open,
  onCanceled,
  lastSubmission,
  onSubmitted,
}: AgentLogExportDialogProps & {
  canDelete: boolean
  open: boolean
  onCanceled: () => void
  lastSubmission: LogExportSubmission<CreateInput> | null
  onSubmitted: (submission: LogExportSubmission<CreateInput>) => void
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
  const periods = agentLogPeriods.map((period) => ({
    value: period,
    label: t(($) => $[`agentDetail.logs.filters.period.${period}`], { ns: 'agentV2' }),
  }))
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
      lastSubmission={lastSubmission}
      onSubmitted={onSubmitted}
      deletion={
        canDelete &&
        ((active) => (
          <LogDeletionPanel
            active={active}
            initial={{
              kind: 'agent',
              period: currentFilters.period,
              customRange: currentFilters.customRange,
              identities: currentFilters.identities,
            }}
            periods={periods}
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
      previewDescription={t(($) => $['export.previewAgentDescription'], { ns: 'appLog' })}
      getCounts={(preview) =>
        preview.counts
          ? { rows: preview.counts.row_count, logs: preview.counts.log_count }
          : undefined
      }
      getLastExportDetails={(task) => {
        return {
          start: task.filters.start,
          end: inclusiveAgentLogEnd(task.filters.end),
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
            options={periods}
            timezone={timezone}
            onChange={({ period, customRange }) =>
              setSelection((previous) => ({ ...previous, period, customRange }))
            }
            disabled={disabled}
            allowCustom={!requiresUpgrade}
          />
          <Field disabled={disabled}>
            <AgentLogSourcePicker
              {...sourcePicker}
              variant="field"
              value={selection.sources}
              onValueChange={(sources) => setSelection((previous) => ({ ...previous, sources }))}
            />
          </Field>
          <Field disabled={disabled}>
            <LogIdentityField
              variant="field"
              identityOptionsApi={identityOptionsApi}
              params={params}
              options={identityOptions}
              value={selection.identities}
              onValueChange={(identities) =>
                setSelection((previous) => ({ ...previous, identities }))
              }
            />
          </Field>
        </>
      )}
    </LogExportSession>
  )
}

export function AgentLogExportDialog(props: AgentLogExportDialogProps) {
  const dialog = useLogExportOpen(exportsApi.post.mutationKey())
  const [lastSubmission, setLastSubmission] = useState<LogExportSubmission<CreateInput> | null>(
    null,
  )

  return (
    <Dialog open={dialog.open} onOpenChange={dialog.onOpenChange}>
      <LogExportTrigger canDelete={dialog.canDelete} disabled={props.planState === 'pending'} />
      <DialogContent>
        {props.planState !== 'pending' && (
          <AgentLogExportSession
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
