import type { ConsoleCallLogsResponse } from '@dify/contracts/api/console/agent/types.gen'
import { skipToken, useInfiniteQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { logDayjs } from '@/features/logs/filters/log-time-range'
import { consoleQuery } from '@/service/console'

export function linkedLogRange(createdAt: number, timezone: string) {
  const minute = logDayjs.unix(createdAt).utc().startOf('minute')
  const format = 'YYYY-MM-DD HH:mm'
  const start = minute.tz(timezone).format(format)
  const end = minute.add(1, 'minute').tz(timezone).format(format)
  // The optional display-name lookup needs an increasing local time range.
  return start < end ? { start, end } : undefined
}

// Only the list returns visibility-filtered caller names. For a bookmark outside
// the displayed page, search the target message's minute, not the entire history.
export function useLinkedAgentLog(
  target: ConsoleCallLogsResponse['target_execution'],
  createdAt?: number | null,
  timezone?: string,
) {
  const range =
    target && timezone && createdAt != null ? linkedLogRange(createdAt, timezone) : undefined
  const { data, isError, hasNextPage, isFetching, fetchNextPage } = useInfiniteQuery(
    consoleQuery.agent.byAgentId.logs.get.infiniteOptions({
      input:
        target && range
          ? (page) => ({
              params: { agent_id: target.agent_id },
              query: {
                page,
                limit: 100,
                sources: ['webapp'],
                ...range,
              },
            })
          : skipToken,
      initialPageParam: 1,
      getNextPageParam: (last, pages) => {
        if (!last.has_more || !last.data.length || last.page !== pages.length) return undefined
        // Keep the lookup bounded even if new rows arrive during pagination.
        const first = pages[0]!
        return pages.length * first.data.length < first.total ? last.page + 1 : undefined
      },
      gcTime: 0,
      retry: false,
      meta: { errorToast: false },
    }),
  )
  const row = data?.pages
    .flatMap((page) => page.data)
    .find(
      (log) =>
        log.is_sub_agent &&
        log.source?.type !== 'workflow' &&
        log.conversation_id === target?.conversation_id,
    )
  useEffect(() => {
    if (!row && hasNextPage && !isFetching && !isError) void fetchNextPage()
  }, [row, hasNextPage, isFetching, isError, fetchNextPage])
  return {
    row: isError ? undefined : row,
    unavailable: isError || (!!range && !row && (isFetching || hasNextPage)),
  }
}
