import type { AgentLogListResponse } from '@dify/contracts/api/console/agent/types.gen'
import type {
  ConversationPagination,
  ConversationWithSummaryPagination,
} from '@dify/contracts/api/console/apps/types.gen'
import type { QueryCacheNotifyEvent, QueryClient, QueryKey } from '@tanstack/react-query'
import { partialMatchKey, useQueryClient } from '@tanstack/react-query'
import { isPlainObject } from 'es-toolkit/predicate'
import { useEffect } from 'react'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'

type LogKind = 'chat' | 'completion' | 'agent'
type AppLogPage = ConversationWithSummaryPagination | ConversationPagination

function logQueries(client: QueryClient, kind: LogKind, id: string) {
  if (kind === 'agent') {
    const logs = consoleQuery.agent.byAgentId.logs
    const messages = logs.byConversationId.messages.get
    const input = { params: { agent_id: id } }
    const list = logs.get.key({ type: 'query', input })
    return {
      detail: messages.key({ type: 'infinite', input }),
      affectedPages(key: QueryKey) {
        function matches(row: AgentLogListResponse['data'][number]) {
          if (!row.unread || row.source?.type !== 'webapp') return false
          // A Workflow execution can share the same ID as a WebApp conversation.
          return [row.source.id, 'webapp'].some((source) =>
            partialMatchKey(
              key,
              messages.key({
                input: {
                  params: { conversation_id: row.conversation_id },
                  query: { sources: [source] },
                },
              }),
            ),
          )
        }
        const pages = client.getQueriesData<AgentLogListResponse>({ queryKey: list })
        // A bookmark can finish reading the WebApp conversation before the list
        // returns its pre-read snapshot. Restart that pending list in this case.
        const linked = partialMatchKey(
          key,
          messages.key({ input: { query: { sources: ['webapp'] } } }),
        )
        return pages.filter(([pageKey, page]) =>
          page
            ? page.data.some(matches)
            : linked && client.getQueryState(pageKey)?.fetchStatus === 'fetching',
        )
      },
    }
  }

  const apps = consoleQuery.apps.byAppId
  const logs = kind === 'chat' ? apps.chatConversations : apps.completionConversations
  const detail = logs.byConversationId.get
  const input = { params: { app_id: id } }
  const list = logs.get.key({ type: 'query', input })
  return {
    detail: detail.key({ type: 'query', input }),
    affectedPages(key: QueryKey) {
      function matches(row: AppLogPage['data'][number]) {
        if (row.read_at) return false
        return partialMatchKey(key, detail.key({ input: { params: { conversation_id: row.id } } }))
      }
      const pages = client.getQueriesData<AppLogPage>({ queryKey: list })
      // A conversation deep link can open before the first app list response.
      return pages.filter(([, page]) => !page || page.data.some(matches))
    },
  }
}

function shouldReconcile(event: QueryCacheNotifyEvent, kind: LogKind) {
  if (event.type === 'updated') {
    if (event.action.type !== 'success' || event.action.manual) return false
    if (kind !== 'agent') return true
    const messages: unknown = event.action.data
    return (
      isPlainObject(messages) &&
      Array.isArray(messages.pages) &&
      messages.pages.some(
        (page) => isPlainObject(page) && Array.isArray(page.data) && page.data.length > 0,
      )
    )
  }
  // Leaving during the first request cancels it and reverts the query to pending/idle.
  // The server may already have committed the receipt. Ask the list instead of guessing.
  return (
    event.type === 'observerRemoved' &&
    !event.query.getObserversCount() &&
    event.query.state.status === 'pending' &&
    event.query.state.fetchStatus === 'idle'
  )
}

export function useLogReadReceipts(kind: LogKind, id: string) {
  const client = useQueryClient()
  useEffect(() => {
    const logs = logQueries(client, kind, id)
    return client.getQueryCache().subscribe((event) => {
      if (!partialMatchKey(event.query.queryKey, logs.detail) || !shouldReconcile(event, kind))
        return

      const affected = logs.affectedPages(event.query.queryKey).map(([key]) => key)
      if (affected.length) void invalidateQueryKeys(client, affected, { exact: true })
    })
  }, [client, kind, id])
}
