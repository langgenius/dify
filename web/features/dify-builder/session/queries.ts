import type { GetDifyBuilderSessionsBySessionIdFixIntentsData } from '@dify/contracts/api/console/dify-builder/types.gen'
import type { QueryClient, QueryExecuteOptions, QueryKey } from '@tanstack/react-query'
import type { consoleClient } from '@/service/console'
import { skipToken } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'

export type SessionSnapshotQueryData = Awaited<
  ReturnType<typeof consoleClient.difyBuilder.sessions.bySessionId.get>
>

export type ConversationPageQueryData = Awaited<
  ReturnType<typeof consoleClient.difyBuilder.sessions.bySessionId.conversation.get>
>

export const sessionSnapshotQueryOptions = (sessionId: string | null) =>
  consoleQuery.difyBuilder.sessions.bySessionId.get.queryOptions({
    input: sessionId ? { params: { session_id: sessionId } } : skipToken,
  })

export const sessionConversationInfiniteOptions = (sessionId: string | null) =>
  consoleQuery.difyBuilder.sessions.bySessionId.conversation.get.infiniteOptions({
    input: sessionId
      ? (pageParam: number | undefined) => ({
          params: { session_id: sessionId },
          query: pageParam === undefined ? { limit: 20 } : { before_seq: pageParam, limit: 20 },
        })
      : skipToken,
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (lastPage) =>
      lastPage.has_more && typeof lastPage.first_seq === 'number' ? lastPage.first_seq : undefined,
  })

export const sessionConversationPageQueryOptions = (
  sessionId: string,
  query: { before_seq?: number; after_seq?: number; limit?: number },
) =>
  consoleQuery.difyBuilder.sessions.bySessionId.conversation.get.queryOptions({
    input: { params: { session_id: sessionId }, query },
  })

export const sessionFixControlQueryOptions = (
  sessionId: string,
  query: GetDifyBuilderSessionsBySessionIdFixIntentsData['query'],
) =>
  consoleQuery.difyBuilder.sessions.bySessionId.fixIntents.get.queryOptions({
    input: { params: { session_id: sessionId }, query },
  })

export async function fetchQueryWithSignal<TData, TError, TQueryKey extends QueryKey>(
  queryClient: QueryClient,
  options: QueryExecuteOptions<TData, TError, TData, TData, TQueryKey>,
  signal: AbortSignal,
): Promise<TData> {
  signal.throwIfAborted()
  const onAbort = () => {
    void queryClient.cancelQueries({ queryKey: options.queryKey, exact: true })
  }
  signal.addEventListener('abort', onAbort, { once: true })
  try {
    const result = await queryClient.query({ ...options, staleTime: 0 })
    signal.throwIfAborted()
    return result
  } finally {
    signal.removeEventListener('abort', onAbort)
  }
}
