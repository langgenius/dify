import type { ChatItem } from '@/app/components/base/chat/types'
import type { CallLogSource } from '@/app/components/workflow/run/subagent-calls/use-call-logs'
import { Button } from '@langgenius/dify-ui/button'
import { skipToken, useQuery } from '@tanstack/react-query'
import { Fragment, Suspense, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AgentRosterResponseContent } from '@/app/components/base/chat/chat/answer/agent-roster-response-content'
import BasicContent from '@/app/components/base/chat/chat/answer/basic-content'
import WorkflowToolActivity from '@/app/components/base/chat/chat/answer/workflow-tool-activity'
import { readWorkflowToolHistory } from '@/app/components/base/chat/workflow-agent-tool-activity'
import {
  CallLogLoadError,
  CallLogLoading,
} from '@/app/components/workflow/run/subagent-calls/load-state'
import { useCallList } from '@/app/components/workflow/run/subagent-calls/use-call-logs'
import { RecordedCall } from '@/features/logs/recorded-call'
import { useVisibleAnswer } from '@/features/logs/use-visible-answer'
import { isUnansweredRequest } from '@/service/client-error'
import { consoleQuery } from '@/service/console'
import { isTransientHttpError } from '@/service/http-error'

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
          <RecordedCall key={call.call_id} calls={[call]} source={source} />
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
  const { visible, observe } = useVisibleAnswer()
  const callIndex = useQuery(
    consoleQuery.apps.byAppId.workflowAppLogs.byWorkflowRunId.agentCallNodeExecutions.get.queryOptions(
      {
        input: visible && runId ? { params: { app_id: appId, workflow_run_id: runId } } : skipToken,
        select: ({ data }) => new Set(data.map((node) => node.node_execution_id)),
        meta: { errorToast: false },
        retry: false,
      },
    ),
  )
  // The lightweight index excludes tool-only turns. Only probe for tools up front
  // when we cannot otherwise offer a Thinking disclosure.
  const [openedRunId, setOpenedRunId] = useState<string>()
  const discoverTools = callIndex.isError || (callIndex.isSuccess && !callIndex.data.size)
  const toolIndex = useQuery(
    consoleQuery.apps.byAppId.workflowRuns.byRunId.nodeExecutions.get.queryOptions({
      input: visible && runId ? { params: { app_id: appId, run_id: runId } } : skipToken,
      enabled: discoverTools || openedRunId === runId,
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
  const failedIndexes = [callIndex, toolIndex].filter(
    ({ error }) => isTransientHttpError(error) || isUnansweredRequest(error),
  )
  const callNodes = callIndex.isSuccess ? callIndex.data : undefined
  const toolNodes = toolIndex.isSuccess ? toolIndex.data : undefined
  const activityIds = new Set([...(toolNodes?.keys() ?? []), ...(callNodes ?? [])])
  const activity =
    runId &&
    [...activityIds].flatMap((id) => {
      const tools = toolNodes?.get(id)
      const hasCalls = callNodes?.has(id)
      if (!tools?.length && !hasCalls) return []
      return [
        <Fragment key={id}>
          {!!tools?.length && <WorkflowToolActivity activities={tools} showNodeTitle={false} />}
          {hasCalls && (
            <RecordedCalls
              source={{
                kind: 'workflow',
                params: { app_id: appId, workflow_run_id: runId, node_execution_id: id },
              }}
            />
          )}
        </Fragment>,
      ]
    })
  return (
    <div ref={observe}>
      {failedIndexes.length > 0 && (
        <Suspense fallback={<CallLogLoading />}>
          <CallLogLoadError
            onRetry={() => {
              for (const index of failedIndexes) void index.refetch()
            }}
          />
        </Suspense>
      )}
      {activity?.length || item.agent_thoughts?.length ? (
        <AgentRosterResponseContent
          item={item}
          showThoughts
          onThinkingOpen={() => setOpenedRunId(runId)}
          content={item.content}
          additionalActivity={
            activity?.length ? (
              <Suspense fallback={<CallLogLoading announce />}>{activity}</Suspense>
            ) : undefined
          }
        />
      ) : (
        <BasicContent item={item} />
      )}
    </div>
  )
}
