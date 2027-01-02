import type { CallLogSummary } from '@dify/contracts/api/console/agent/types.gen'
import type { RefObject } from 'react'
import type { ChatItem } from '@/app/components/base/chat/types'
import type { CallLogSource } from '@/app/components/workflow/run/subagent-calls/use-call-logs'
import { Button } from '@langgenius/dify-ui/button'
import { Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { AgentRosterResponseContent } from '@/app/components/base/chat/chat/answer/agent-roster-response-content'
import BasicContent from '@/app/components/base/chat/chat/answer/basic-content'
import {
  CallLogLoadError,
  CallLogLoading,
} from '@/app/components/workflow/run/subagent-calls/load-state'
import { useCallList } from '@/app/components/workflow/run/subagent-calls/use-call-logs'
import { matchesAgentLogTarget } from '@/features/logs/agent-log-location'
import { RecordedCall } from '@/features/logs/recorded-call'
import { useVisibleAnswer } from '@/features/logs/use-visible-answer'
import { getHttpErrorStatus } from '@/service/http-error'

export function AgentLogAnswer({
  agentId,
  conversationId,
  item,
  delegated,
  targetRef,
  previewCalls,
}: {
  agentId: string
  conversationId: string
  item: ChatItem
  delegated: boolean
  targetRef?: RefObject<HTMLDivElement | null>
  previewCalls?: ReturnType<typeof useCallList>
}) {
  const { t } = useTranslation(['agentRoster'])
  const { visible, observe } = useVisibleAnswer()
  const source: CallLogSource = delegated
    ? { kind: 'native', params: { agent_id: agentId, source_call_id: item.id } }
    : {
        kind: 'message',
        params: { agent_id: agentId, conversation_id: conversationId, message_id: item.id },
      }
  const ownCalls = useCallList(!previewCalls && (visible || targetRef) ? source : undefined)
  const logs = previewCalls ?? ownCalls
  const byId = new Map<string, CallLogSummary>()
  if (!logs.isError) {
    for (const response of logs.data?.pages ?? []) {
      if (
        delegated &&
        !matchesAgentLogTarget(response.target_execution, agentId, conversationId, item.id)
      )
        continue
      // Keep each recorded call at its timestamp even if another tool ran
      // between continuations. The detail still carries the follow-up relationship.
      for (const call of response.page?.items ?? [])
        byId.set(call.call_id, { ...call, previous_call_id: undefined })
    }
  }

  return (
    <div
      ref={targetRef ?? observe}
      className={targetRef ? 'rounded-lg bg-state-accent-hover p-1' : undefined}
    >
      {byId.size || item.agent_thoughts?.length ? (
        <AgentRosterResponseContent
          item={{ ...item, agent_calls: [...byId.values()] }}
          showThoughts
          content={item.content}
          renderAgentCall={(calls) => (
            <Suspense
              fallback={<CallLogLoading announce={calls[0].call_id === byId.keys().next().value} />}
            >
              <RecordedCall source={source} calls={calls} />
            </Suspense>
          )}
          additionalActivity={
            logs.hasNextPage && !logs.isError ? (
              <Button
                variant="ghost"
                size="sm"
                loading={logs.isFetchingNextPage}
                onClick={() => void logs.fetchNextPage()}
              >
                {t(($) => $['roster.loadMore'])}
              </Button>
            ) : undefined
          }
        />
      ) : (
        <BasicContent item={item} />
      )}
      {logs.isError && ![403, 404, 410].includes(getHttpErrorStatus(logs.error) ?? 0) && (
        <CallLogLoadError onRetry={() => void logs.refetch()} />
      )}
    </div>
  )
}
