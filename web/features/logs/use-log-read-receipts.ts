import type { AgentLogListResponse } from '@dify/contracts/api/console/agent/types.gen'
import type {
  ConversationPagination,
  ConversationWithSummaryPagination,
} from '@dify/contracts/api/console/apps/types.gen'
import type { QueryCacheNotifyEvent, QueryKey } from '@tanstack/react-query'
import { partialMatchKey, useQueryClient } from '@tanstack/react-query'
import { isPlainObject } from 'es-toolkit/predicate'
import { useEffect } from 'react'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'

type LogKind = 'chat' | 'completion' | 'agent'
type LogPage = ConversationWithSummaryPagination | ConversationPagination | AgentLogListResponse
type LogRow = LogPage['data'][number]

function logQueries(kind: LogKind, id: string) {
  if (kind === 'agent') {
    const logs = consoleQuery.agent.byAgentId.logs
    const messages = logs.byConversationId.messages.get
    const input = { params: { agent_id: id } }
    return {
      list: logs.get.key({ type: 'query', input }),
      detail: messages.key({ type: 'query', input }),
      matches(row: LogRow, key: QueryKey) {
        if (!('unread' in row) || !row.unread || row.source?.type !== 'webapp') return false
        // A Workflow execution can share the same ID as a WebApp conversation.
        return partialMatchKey(
          key,
          messages.key({
            input: {
              params: { conversation_id: row.conversation_id },
              query: { sources: [row.source.id] },
            },
          }),
        )
      },
    }
  }

  const apps = consoleQuery.apps.byAppId
  const logs = kind === 'chat' ? apps.chatConversations : apps.completionConversations
  const detail = logs.byConversationId.get
  const input = { params: { app_id: id } }
  return {
    list: logs.get.key({ type: 'query', input }),
    detail: detail.key({ type: 'query', input }),
    matches(row: LogRow, key: QueryKey) {
      if ('unread' in row || row.read_at) return false
      return partialMatchKey(key, detail.key({ input: { params: { conversation_id: row.id } } }))
    },
  }
}

function shouldReconcile(event: QueryCacheNotifyEvent, kind: LogKind) {
  if (event.type === 'updated') {
    if (event.action.type !== 'success' || event.action.manual) return false
    if (kind !== 'agent') return true
    const messages: unknown = event.action.data
    return isPlainObject(messages) && Array.isArray(messages.data) && messages.data.length > 0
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
    const logs = logQueries(kind, id)
    return client.getQueryCache().subscribe((event) => {
      if (!partialMatchKey(event.query.queryKey, logs.detail) || !shouldReconcile(event, kind))
        return

      const affected = client
        .getQueriesData<LogPage>({ queryKey: logs.list })
        .filter(([, page]) => {
          // A conversation deep link can open before the first app list response.
          if (!page) return kind !== 'agent'
          return page.data.some((row) => logs.matches(row, event.query.queryKey))
        })
        .map(([key]) => key)
      if (affected.length) void invalidateQueryKeys(client, affected, { exact: true })
    })
  }, [client, kind, id])
}
