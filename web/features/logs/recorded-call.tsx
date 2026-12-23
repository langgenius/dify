import type { CallLogSummary } from '@dify/contracts/api/console/apps/types.gen'
import type { CallLogSource } from '@/app/components/workflow/run/subagent-calls/use-call-logs'
import { zAgentAppPartial } from '@dify/contracts/api/console/agent/zod.gen'
import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'
import {
  AgentCallActivity,
  AgentCallExchange,
} from '@/app/components/base/chat/chat/answer/agent-call-activity'
import { TextLink } from '@/app/components/base/text-link'
import {
  CallLogLoadError,
  CallLogLoading,
} from '@/app/components/workflow/run/subagent-calls/load-state'
import {
  useCallAgent,
  useCallDetail,
} from '@/app/components/workflow/run/subagent-calls/use-call-logs'
import { getAgentLogHref } from './agent-log-location'

// The baseline contract predates target_icon. Accept only Agent display fields.
const displayIcon = zAgentAppPartial
  .pick({
    icon_type: true,
    icon: true,
    icon_background: true,
    icon_url: true,
  })
  .partial()

function matchesCall(call: CallLogSummary, detail: CallLogSummary) {
  return (
    detail.call_id === call.call_id &&
    detail.target_kind === call.target_kind &&
    detail.target_id === call.target_id
  )
}

type RecordedExchangeProps = {
  source: CallLogSource
  callId: string
  expected?: CallLogSummary
  visibleName?: string
}

export function RecordedExchange({ source, callId, expected, visibleName }: RecordedExchangeProps) {
  const { t } = useTranslation(['agentV2', 'workflow'])
  const { detailPages, detail } = useCallDetail(source, callId, true)
  if (detailPages.isPending || detailPages.isRefetching) return <CallLogLoading />
  if (
    detailPages.isError ||
    detail?.call_id !== callId ||
    (expected && !matchesCall(expected, detail))
  )
    return <CallLogLoadError onRetry={() => void detailPages.refetch()} />

  const agentLogHref = getAgentLogHref(detail.target_execution)
  return (
    <div className="flex flex-col">
      <AgentCallExchange
        call={detail}
        visibleName={visibleName}
        isFollowUp={!!detail.previous_call_id}
        recorded
      />
      {detailPages.hasNextPage && (
        <Button
          variant="ghost"
          size="sm"
          loading={detailPages.isFetchingNextPage}
          onClick={() => void detailPages.fetchNextPage()}
        >
          {t(($) => $['common.loadMore'], { ns: 'workflow' })}
        </Button>
      )}
      {agentLogHref && (
        <div className="py-1 system-xs-medium">
          <TextLink href={agentLogHref}>{t(($) => $['subagentCalls.openAgentLogs'])}</TextLink>
        </div>
      )}
    </div>
  )
}

export function RecordedCall({
  source,
  calls,
}: {
  source: CallLogSource
  calls: [CallLogSummary, ...CallLogSummary[]]
}) {
  const [call] = calls
  const agent = useCallAgent(call)
  // Observe the existing exchange query. Only the expanded panel requests it.
  const { detail } = useCallDetail(source, call.call_id, false)
  const display =
    detail &&
    detail.status !== 'not_executed' &&
    call.target_kind === 'dify' &&
    matchesCall(call, detail)
      ? detail
      : undefined
  const name =
    display && 'target_name' in display && typeof display.target_name === 'string'
      ? display.target_name.trim()
      : undefined
  const icon =
    display && 'target_icon' in display
      ? displayIcon.safeParse(display.target_icon).data
      : undefined
  return (
    <AgentCallActivity
      calls={calls}
      name={call.target_kind === 'temporary' ? call.task_title?.trim() : name || agent?.name}
      icon={icon?.icon_type ? icon : agent}
    >
      {calls.map((exchange) => (
        <RecordedExchange
          key={exchange.call_id}
          source={source}
          callId={exchange.call_id}
          expected={exchange}
          visibleName={agent?.name}
        />
      ))}
    </AgentCallActivity>
  )
}
