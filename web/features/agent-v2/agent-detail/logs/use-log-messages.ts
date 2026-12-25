import { skipToken, useInfiniteQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { consoleQuery } from '@/service/console'

export function useLogMessages(
  params: { agent_id: string; conversation_id: string } | undefined,
  sources?: string[],
  targetMessageId?: string,
) {
  const messagesQuery = useInfiniteQuery(
    consoleQuery.agent.byAgentId.logs.byConversationId.messages.get.infiniteOptions({
      input: !params
        ? skipToken
        : (page) => ({
            params,
            query: {
              limit: 100,
              page,
              sort_by: 'created_at',
              sort_order: 'asc',
              sources,
            },
          }),
      initialPageParam: 1,
      getNextPageParam: (last, pages) =>
        last.has_more && last.data.length && last.page === pages.length ? last.page + 1 : undefined,
      retry: false,
      meta: { errorToast: false },
    }),
  )
  const messages = messagesQuery.data?.pages.flatMap((page) => page.data) ?? []
  const targetMessage = targetMessageId
    ? messages.find(
        (message) =>
          message.conversation_id === params?.conversation_id &&
          message.message_id === targetMessageId,
      )
    : undefined
  const found = !targetMessageId || !!targetMessage
  const { fetchNextPage, hasNextPage, isFetching, isError } = messagesQuery
  const searching = !found && hasNextPage && !isError
  useEffect(() => {
    if (searching && !isFetching) void fetchNextPage()
  }, [searching, isFetching, fetchNextPage])
  return { messagesQuery, messages, targetMessage, found, searching }
}
