import type { CallLogSummary } from '@dify/contracts/api/console/apps/types.gen'
import type { ChatItem } from '@/app/components/base/chat/types'
import type { CallLogSource } from '@/app/components/workflow/run/subagent-calls/use-call-logs'
import { Button } from '@langgenius/dify-ui/button'
import { skipToken, useQuery } from '@tanstack/react-query'
import { Suspense, useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  AgentCallActivity,
  AgentCallExchange,
} from '@/app/components/base/chat/chat/answer/agent-call-activity'
import { AgentRosterResponseContent } from '@/app/components/base/chat/chat/answer/agent-roster-response-content'
import BasicContent from '@/app/components/base/chat/chat/answer/basic-content'
import WorkflowToolActivity from '@/app/components/base/chat/chat/answer/workflow-tool-activity'
import { readWorkflowToolHistory } from '@/app/components/base/chat/workflow-agent-tool-activity'
import { TextLink } from '@/app/components/base/text-link'
import {
  CallLogLoadError,
  CallLogLoading,
} from '@/app/components/workflow/run/subagent-calls/load-state'
import {
  useCallAgent,
  useCallDetail,
  useCallList,
} from '@/app/components/workflow/run/subagent-calls/use-call-logs'
import { consoleQuery } from '@/service/console'

type RecordedCallProps = { source: CallLogSource; call: CallLogSummary }

function RecordedExchange({ source, call }: RecordedCallProps) {
  const { t } = useTranslation(['agentV2', 'workflow'])
  const { detailPages, detail } = useCallDetail(source, call.call_id, true)
  if (detailPages.isPending) return <CallLogLoading />
  if (!detail) return <CallLogLoadError onRetry={() => void detailPages.refetch()} />

  return (
    <div className="flex flex-col">
      <AgentCallExchange call={detail} isFollowUp={!!detail.previous_call_id} recorded />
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
      {detail.target_execution && (
        <div className="py-1 system-xs-medium">
          <TextLink href={`/agents/${encodeURIComponent(detail.target_execution.agent_id)}/logs`}>
            {t(($) => $['subagentCalls.openAgentLogs'])}
          </TextLink>
        </div>
      )}
    </div>
  )
}

function RecordedCall({ source, call }: RecordedCallProps) {
  const agent = useCallAgent(call)
  return (
    <AgentCallActivity calls={[call]} name={agent?.name} icon={agent}>
      <RecordedExchange source={source} call={call} />
    </AgentCallActivity>
  )
}

function RecordedCalls({ source }: { source: CallLogSource }) {
  const { t } = useTranslation(['agentRoster'])
  const logs = useCallList(source)
  if (logs.isPending) return <CallLogLoading />
  if (!logs.data) return <CallLogLoadError onRetry={() => void logs.refetch()} />

  return (
    <>
      {logs.data.pages
        .flatMap(({ page }) => page?.items ?? [])
        .map((call) => (
          <RecordedCall key={call.call_id} call={call} source={source} />
        ))}
      {logs.hasNextPage && (
        <Button
          variant="ghost"
          size="sm"
          loading={logs.isFetchingNextPage}
          onClick={() => void logs.fetchNextPage()}
        >
          {t(($) => $['roster.loadMore'])}
        </Button>
      )}
    </>
  )
}

export function ChatflowAgentLog({ appId, item }: { appId: string; item: ChatItem }) {
  const runId = item.workflow_run_id
  // A long conversation may have many runs. Only read activity for answers near the viewport.
  const [visible, setVisible] = useState(false)
  const observe = useCallback((element: HTMLDivElement | null) => {
    if (!element) return
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisible(true)
          observer.disconnect()
        }
      },
      { rootMargin: '200px' },
    )
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  const { data: callNodes } = useQuery(
    consoleQuery.apps.byAppId.workflowAppLogs.byWorkflowRunId.agentCallNodeExecutions.get.queryOptions(
      {
        input: visible && runId ? { params: { app_id: appId, workflow_run_id: runId } } : skipToken,
        select: ({ data }) => new Set(data.map((node) => node.node_execution_id)),
        meta: { errorToast: false },
        retry: false,
      },
    ),
  )
  const { data: toolNodes } = useQuery(
    consoleQuery.apps.byAppId.workflowRuns.byRunId.nodeExecutions.get.queryOptions({
      input: visible && runId ? { params: { app_id: appId, run_id: runId } } : skipToken,
      select: ({ data }) =>
        new Map(
          data
            .filter((node) => node.node_type === 'agent')
            .map((node) => [
              node.id,
              readWorkflowToolHistory(node.execution_metadata, node.id, node.node_id ?? ''),
            ]),
        ),
      meta: { errorToast: false },
      retry: false,
    }),
  )
  const activityIds = new Set([...(toolNodes?.keys() ?? []), ...(callNodes ?? [])])
  const activity =
    runId &&
    [...activityIds].flatMap((id) => {
      const tools = toolNodes?.get(id)
      const hasCalls = callNodes?.has(id)
      if (!tools?.length && !hasCalls) return []
      return [
        // Activity translations load on first expansion. Keep the conversation visible.
        <Suspense key={id} fallback={<CallLogLoading />}>
          {!!tools?.length && <WorkflowToolActivity activities={tools} showNodeTitle={false} />}
          {hasCalls && (
            <RecordedCalls
              source={{
                kind: 'workflow',
                params: { app_id: appId, workflow_run_id: runId, node_execution_id: id },
              }}
            />
          )}
        </Suspense>,
      ]
    })
  return (
    <div ref={observe}>
      {activity?.length || item.agent_thoughts?.length ? (
        <AgentRosterResponseContent
          item={item}
          showThoughts
          content={item.content}
          additionalActivity={activity?.length ? activity : undefined}
        />
      ) : (
        <BasicContent item={item} />
      )}
    </div>
  )
}
