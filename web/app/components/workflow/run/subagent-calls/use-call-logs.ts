import type {
  CallLogSummary,
  ConsoleCallLogsResponse,
  PreviewCallStatus,
} from '@dify/contracts/api/console/apps/types.gen'
import type { InfiniteData, QueryClient, UseQueryResult } from '@tanstack/react-query'
import type { NodeTracing } from '@/types/workflow'
import { skipToken, useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { isUnansweredRequest } from '@/service/client-error'
import { consoleQuery } from '@/service/console'
import { isTransientHttpError } from '@/service/http-error'
import { mergeCallStatus, normalizeId } from '../../hooks/preview-call-status'

const workflowNodeCallLogs =
  consoleQuery.apps.byAppId.workflowAppLogs.byWorkflowRunId.nodeExecutions.byNodeExecutionId
    .agentCalls.get
const draftNodeCallLogs =
  consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.byNodeExecutionId.agentCalls.get
const messageCallLogs =
  consoleQuery.agent.byAgentId.logs.byConversationId.messages.byMessageId.agentCalls.get
const nativeCallLogs = consoleQuery.agent.byAgentId.logs.agentCalls.bySourceCallId.get

export function shouldShowCallRetry(
  query: Pick<UseQueryResult, 'error' | 'isPending' | 'isFetchedAfterMount'>,
) {
  // Retrying without cached data resets the query to pending and clears the error.
  return (
    (query.isPending && query.isFetchedAfterMount) ||
    isTransientHttpError(query.error) ||
    isUnansweredRequest(query.error)
  )
}

export type CallLogSource =
  | {
      kind: 'workflow'
      params: { app_id: string; workflow_run_id: string; node_execution_id: string }
    }
  | { kind: 'draft'; params: { app_id: string; node_id: string; node_execution_id: string } }
  | { kind: 'message'; params: { agent_id: string; conversation_id: string; message_id: string } }
  | { kind: 'native'; params: { agent_id: string; source_call_id: string } }

export function updateDraftCallCache(
  queryClient: QueryClient,
  appId: string,
  trace: NodeTracing,
  statuses: ReadonlyMap<string, PreviewCallStatus>,
) {
  const queryKey = draftNodeCallLogs.key({
    type: 'infinite',
    input: { params: { app_id: appId, node_id: trace.node_id, node_execution_id: trace.id } },
  })
  queryClient.setQueriesData<InfiniteData<ConsoleCallLogsResponse>>(
    // A status check does not grant access to a previously denied detail.
    { queryKey, predicate: (query) => query.state.status === 'success' },
    (data) => {
      if (!data) return
      let changed = false
      function update<T extends CallLogSummary>(call: T) {
        const next = mergeCallStatus(call, statuses.get(normalizeId(call.call_id)))
        if (next !== call) changed = true
        return next
      }
      const pages = data.pages.map((response) => ({
        ...response,
        ...(response.detail && { detail: update(response.detail) }),
        ...(response.page?.items && {
          page: { ...response.page, items: response.page.items.map(update) },
        }),
      }))
      if (changed) return { ...data, pages }
    },
  )
}

export function useCallAgent(call: CallLogSummary | undefined) {
  const { data: nativeAgent } = useQuery(
    consoleQuery.agent.byAgentId.get.queryOptions({
      input: call?.target_kind === 'dify' ? { params: { agent_id: call.target_id } } : skipToken,
      meta: { errorToast: false },
      retry: false,
    }),
  )
  const { data: externalAgent } = useQuery(
    consoleQuery.externalAgents.byAgentId.get.queryOptions({
      input:
        call?.target_kind === 'external' ? { params: { agent_id: call.target_id } } : skipToken,
      select: ({ asset }) => asset,
      meta: { errorToast: false },
      retry: false,
    }),
  )
  return nativeAgent ?? externalAgent
}

export function useCallDetail(source: CallLogSource | undefined, callId: string, open: boolean) {
  const detailQuery = (afterSequence: number | null) => ({
    call_id: callId,
    ...(afterSequence === null ? {} : { after_sequence: afterSequence }),
  })
  const detailOptions = {
    initialPageParam: null as number | null,
    getNextPageParam: (response: ConsoleCallLogsResponse) =>
      response.detail?.has_more ? response.detail.next_sequence : undefined,
    enabled: open,
    meta: { errorToast: false } as const,
    retry: false,
  }
  const detailPages = useInfiniteQuery(
    source?.kind === 'message'
      ? messageCallLogs.infiniteOptions({
          ...detailOptions,
          input: (cursor) => ({ params: source.params, query: detailQuery(cursor) }),
        })
      : source?.kind === 'native'
        ? nativeCallLogs.infiniteOptions({
            ...detailOptions,
            input: (cursor) => ({ params: source.params, query: detailQuery(cursor) }),
          })
        : source?.kind === 'draft'
          ? draftNodeCallLogs.infiniteOptions({
              ...detailOptions,
              input: (cursor) => ({ params: source.params, query: detailQuery(cursor) }),
            })
          : workflowNodeCallLogs.infiniteOptions({
              ...detailOptions,
              input: source
                ? (cursor) => ({ params: source.params, query: detailQuery(cursor) })
                : skipToken,
            }),
  )
  // A collapsed row keeps observing the query. Never restore the previous
  // authorization while rechecking it or after the server denies access.
  const latestDetail =
    detailPages.isSuccess && !detailPages.isRefetching
      ? detailPages.data.pages.at(-1)?.detail
      : undefined
  const detail = latestDetail
    ? {
        ...latestDetail,
        messages: detailPages.data?.pages.flatMap((page) => page.detail?.messages ?? []),
      }
    : undefined
  return { detailPages, detail }
}

export function useCallList(source: CallLogSource | undefined) {
  const listQuery = (afterCallId: string | null) => ({
    historical: false,
    limit: 100,
    ...(afterCallId ? { after_call_id: afterCallId } : {}),
  })
  const listOptions = {
    // The delegation header and answer share a single mounted handoff.
    // Its cache is dropped once the last observer leaves.
    ...(source?.kind === 'native' ? { refetchOnMount: false } : {}),
    initialPageParam: null as string | null,
    getNextPageParam: (response: ConsoleCallLogsResponse) =>
      response.page?.next_call_id ?? undefined,
    meta: { errorToast: false } as const,
    retry: false,
  }
  return useInfiniteQuery(
    source?.kind === 'message'
      ? messageCallLogs.infiniteOptions({
          ...listOptions,
          input: (cursor) => ({ params: source.params, query: listQuery(cursor) }),
        })
      : source?.kind === 'native'
        ? nativeCallLogs.infiniteOptions({
            ...listOptions,
            input: (cursor) => ({ params: source.params, query: listQuery(cursor) }),
          })
        : source?.kind === 'draft'
          ? draftNodeCallLogs.infiniteOptions({
              ...listOptions,
              input: (cursor) => ({ params: source.params, query: listQuery(cursor) }),
            })
          : workflowNodeCallLogs.infiniteOptions({
              ...listOptions,
              input: source
                ? (cursor) => ({ params: source.params, query: listQuery(cursor) })
                : skipToken,
            }),
  )
}
