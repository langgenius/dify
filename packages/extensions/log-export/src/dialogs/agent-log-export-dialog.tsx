import type { LogExportSubmission } from '@dify-ext/log-export/types'
import type { LogExportIdentityLabel } from '@dify/contracts/api/console/agent/types.gen'
import type { consoleClient } from '@dify/web-sdk/console'
import type { CloudSandboxPlanState } from '@dify/web-sdk/logs'
import type { ReactNode } from 'react'
import { LogExportTrigger } from '@dify-ext/log-export/dialog'
import { LogExportSession } from '@dify-ext/log-export/session'
import { useLogExportOpen } from '@dify-ext/log-export/use-log-export'
import { inclusiveAgentLogEnd } from '@dify-ext/log-export/utils'
import { zAgentLogExportCreatePayload } from '@dify/contracts/api/console/agent/zod.gen'
import { consoleQuery } from '@dify/web-sdk/console'
import { LogIdentityField, logIdentityLabels, LogTimeRangePicker } from '@dify/web-sdk/logs'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { Field } from '@langgenius/dify-ui/field'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'

const exportsApi = consoleQuery.agent.byAgentId.logExports
const identityOptionsApi = consoleQuery.agent.byAgentId.logs.identityOptions.get
const bodySchema = zAgentLogExportCreatePayload.strict()

type CreateInput = Parameters<typeof consoleClient.agent.byAgentId.logExports.post>[0]

type AgentLogFilterState = {
  period: string
  customRange?: { start: string; end: string }
  sources: string[]
  identities: LogExportIdentityLabel[]
}

type AgentLogExportDialogProps = {
  agentId: string
  initialFilters: AgentLogFilterState
  periodOptions: Array<{ value: string; label: string }>
  buildQuery: (
    filters: AgentLogFilterState,
    timezone: string,
    now?: number,
  ) => {
    account_ids?: string[]
    end?: string
    end_user_ids?: string[]
    sources?: string[]
    start?: string
  }
  renderSourcePicker: (props: {
    value: string[]
    onValueChange: (sources: string[]) => void
  }) => ReactNode
  resolveSourceNames: (sourceIds: readonly string[]) => string[]
  identityOptions: LogExportIdentityLabel[]
  planState: CloudSandboxPlanState
  timezone: string
}

function AgentLogExportSession({
  agentId,
  initialFilters,
  periodOptions,
  buildQuery,
  renderSourcePicker,
  resolveSourceNames,
  identityOptions,
  planState,
  timezone,
  open,
  onCanceled,
  lastSubmission,
  onSubmitted,
}: AgentLogExportDialogProps & {
  open: boolean
  onCanceled: () => void
  lastSubmission: LogExportSubmission<CreateInput> | null
  onSubmitted: (submission: LogExportSubmission<CreateInput>) => void
}) {
  const { t } = useTranslation(['appLog'])
  const [selection, setSelection] = useState<AgentLogFilterState>(initialFilters)
  const [openedAt] = useState(() => Date.now())
  const params = { agent_id: agentId }
  const { data: appName = '' } = useQuery(
    consoleQuery.agent.byAgentId.get.queryOptions({
      input: { params },
      select: (agent) => agent.name,
    }),
  )
  const query = buildQuery(selection, timezone, openedAt)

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
          sources: resolveSourceNames(task.filters.sources),
          identities: logIdentityLabels(task.filters, task.identity_labels ?? []),
        }
      }}
      createBody={(counts) => ({
        ...buildQuery(selection, timezone),
        estimated_rows: counts?.rows,
        identity_labels: selection.identities.length ? selection.identities : undefined,
      })}
    >
      {({ disabled, requiresUpgrade }) => (
        <>
          <LogTimeRangePicker
            variant="field"
            value={selection}
            options={periodOptions}
            timezone={timezone}
            onChange={({ period, customRange }) =>
              setSelection((previous) => ({ ...previous, period, customRange }))
            }
            disabled={disabled}
            allowCustom={!requiresUpgrade}
          />
          <Field disabled={disabled}>
            {renderSourcePicker({
              value: selection.sources,
              onValueChange: (sources) => setSelection((previous) => ({ ...previous, sources })),
            })}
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
      <LogExportTrigger disabled={props.planState === 'pending'} />
      <DialogContent>
        {props.planState !== 'pending' && (
          <AgentLogExportSession
            {...props}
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
