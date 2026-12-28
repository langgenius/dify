import type { ConsoleCallLogsResponse } from '@dify/contracts/api/console/agent/types.gen'
import { skipToken, useInfiniteQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { logDayjs } from '@/features/logs/filters/log-time-range'
import { consoleQuery } from '@/service/console'

const MAX_ROLLBACK_MINUTES = 180

export function linkedLogRange(createdAt: number, timezone: string) {
  const instant = logDayjs.unix(createdAt).utc().startOf('minute')
  const local = (minutes: number) => instant.add(minutes, 'minute').tz(timezone)
  const format = 'YYYY-MM-DD HH:mm'
  const start = local(0)
  const offset = start.utcOffset()
  const rollback = offset - local(MAX_ROLLBACK_MINUTES).utcOffset()

  // Console parses ambiguous wall times as their later occurrence. For the first
  // occurrence, find the transition and bracket it with the last unique minute
  // and the first repeated minute (exclusive, on its second occurrence).
  if (rollback > 0 && rollback <= MAX_ROLLBACK_MINUTES && local(rollback).utcOffset() < offset) {
    let low = 0
    let high = rollback
    while (high - low > 1) {
      const mid = Math.floor((low + high) / 2)
      if (local(mid).utcOffset() === offset) low = mid
      else high = mid
    }
    return {
      start: local(high - rollback - 1).format(format),
      end: local(high).format(format),
    }
  }
  return { start: start.format(format), end: local(1).format(format) }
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
