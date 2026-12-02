import type { QueryParam } from './log-filters'
import type { LogIdentity } from '@/features/logs/filters/log-identity'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import { APP_PAGE_LIMIT } from '@/config'
import { consoleQuery } from '@/service/console'
import { toLogFilters } from './log-filters'

export const defaultLogQueryParams: QueryParam = {
  period: '2',
  annotation_status: 'all',
  sort_by: '-created_at',
}

export const logsStateCache = new Map<
  string,
  { queryParams: QueryParam; limit: number; identityOptionsBeforeFilter: LogIdentity[] }
>()

export function buildAppLogQuery({
  requestQueryParams,
  page,
  limit,
  planState,
  timezone,
  isChatMode = true,
}: {
  requestQueryParams: QueryParam
  page: number
  limit: number
  planState: CloudSandboxPlanState
  timezone: string
  isChatMode?: boolean
}) {
  const filters = toLogFilters(
    isChatMode ? requestQueryParams : { ...requestQueryParams, sort_by: undefined },
    planState,
    timezone,
  )
  if (!isChatMode) delete filters.sort_by
  return { ...filters, page, limit }
}

/**
 * Returns the exact chat log QueryOptions used on initial mount of the Logs page.
 */
export function getInitialChatLogListQueryOptions({
  appId,
  planState,
  timezone,
}: {
  appId: string
  planState: CloudSandboxPlanState
  timezone: string
}) {
  const cachedState = logsStateCache.get(appId)
  const query = buildAppLogQuery({
    requestQueryParams: cachedState?.queryParams ?? defaultLogQueryParams,
    page: 1,
    limit: cachedState?.limit ?? APP_PAGE_LIMIT,
    planState,
    timezone,
  })

  return consoleQuery.apps.byAppId.chatConversations.get.queryOptions({
    input: { params: { app_id: appId }, query },
  })
}

/**
 * Returns the exact completion log QueryOptions used on initial mount of the Logs page.
 */
export function getInitialCompletionLogListQueryOptions({
  appId,
  planState,
  timezone,
}: {
  appId: string
  planState: CloudSandboxPlanState
  timezone: string
}) {
  const cachedState = logsStateCache.get(appId)
  const query = buildAppLogQuery({
    requestQueryParams: cachedState?.queryParams ?? defaultLogQueryParams,
    page: 1,
    limit: cachedState?.limit ?? APP_PAGE_LIMIT,
    planState,
    timezone,
    isChatMode: false,
  })

  return consoleQuery.apps.byAppId.completionConversations.get.queryOptions({
    input: { params: { app_id: appId }, query },
  })
}
