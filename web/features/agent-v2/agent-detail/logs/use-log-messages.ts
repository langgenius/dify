import type { AgentLogMessageItemResponse } from '@dify/contracts/api/console/agent/types.gen'
import { skipToken, useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { consoleQuery } from '@/service/console'
import { linkedLogRange } from './use-linked-agent-log'

type LogParams = { agent_id: string; conversation_id: string }
const pageSize = 100

function useMessagePages(
  params: LogParams | undefined,
  sources: string[] | undefined,
  initialPageParam: number,
) {
  return useInfiniteQuery(
    consoleQuery.agent.byAgentId.logs.byConversationId.messages.get.infiniteOptions({
      input: !params
        ? skipToken
        : (page) => ({
            params,
            query: {
              limit: pageSize,
              page,
              sort_by: 'created_at',
              sort_order: 'asc',
              sources,
            },
          }),
      initialPageParam,
      getPreviousPageParam: (first, _pages, page) =>
        first.page === page && page > 1 ? page - 1 : undefined,
      getNextPageParam: (last, _pages, page) =>
        last.has_more && last.data.length && last.page === page ? last.page + 1 : undefined,
      retry: false,
      meta: { errorToast: false },
    }),
  )
}

// A message detail can suggest a position, never authorize a log entry. Count
// earlier rows with the same source filter and verify the ID on the resulting page.
function useLinkedPage(
  params: LogParams | undefined,
  sources: string[] | undefined,
  messageId?: string,
  timezone?: string,
) {
  const hint = useQuery(
    consoleQuery.agent.byAgentId.messages.byMessageId.get.queryOptions({
      input:
        params && messageId && timezone
          ? { params: { agent_id: params.agent_id, message_id: messageId } }
          : skipToken,
      select: (message) =>
        message.id === messageId &&
        message.conversation_id === params?.conversation_id &&
        message.created_at != null &&
        timezone
          ? linkedLogRange(message.created_at, timezone)?.start
          : undefined,
      retry: false,
      gcTime: 0,
      refetchOnWindowFocus: false,
      meta: { errorToast: false },
    }),
  )
  const before = useQuery(
    consoleQuery.agent.byAgentId.logs.byConversationId.messages.get.queryOptions({
      input:
        params && hint.data
          ? { params, query: { end: hint.data, sources, limit: 1, page: 1 } }
          : skipToken,
      select: (result) => Math.floor(result.total / pageSize) + 1,
      retry: false,
      gcTime: 0,
      refetchOnWindowFocus: false,
      meta: { errorToast: false },
    }),
  )
  return { page: before.data, locating: hint.isLoading || before.isLoading }
}

export function useLogMessages(
  params: LogParams | undefined,
  sources?: string[],
  targetMessageId?: string,
  timezone?: string,
) {
  const history = useMessagePages(params, sources, 1)
  const first = history.data?.pages[0]
  const matches = (message: AgentLogMessageItemResponse) =>
    message.conversation_id === params?.conversation_id && message.message_id === targetMessageId
  // The two positioning requests cost more than paging through a short history.
  const seek =
    targetMessageId &&
    first?.has_more &&
    first.total > 3 * pageSize &&
    !history.data?.pages.some((entry) => entry.data.some(matches))
  const { page, locating } = useLinkedPage(
    seek ? params : undefined,
    sources,
    targetMessageId,
    timezone,
  )
  const nearby = useMessagePages(page && page > 1 ? params : undefined, sources, page ?? 1)
  const hit = nearby.data?.pages.some((entry) => entry.data.some(matches))
  const messagesQuery = hit ? nearby : history
  const messages = messagesQuery.data?.pages.flatMap((page) => page.data) ?? []
  const targetMessage = targetMessageId ? messages.find(matches) : undefined
  const found = !targetMessageId || !!targetMessage
  const { fetchNextPage, hasNextPage, isFetching, isError } = messagesQuery
  // Fast pages can resolve before React renders a fetching state. Advance the
  // fallback search whenever the last loaded page changes as well.
  const searchAfterPage =
    !found && hasNextPage && !isError ? messagesQuery.data?.pages.at(-1)?.page : undefined
  const waiting = isFetching || locating || nearby.isLoading
  useEffect(() => {
    if (searchAfterPage !== undefined && !waiting) void fetchNextPage()
  }, [searchAfterPage, waiting, fetchNextPage])
  return { messagesQuery, messages, targetMessage, found, searching: searchAfterPage !== undefined }
}
