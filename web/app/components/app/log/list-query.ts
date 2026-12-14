import type {
  ConversationPagination,
  ConversationWithSummaryPagination,
} from '@dify/contracts/api/console/apps/types.gen'
import type { QueryFunction, QueryFunctionContext, QueryKey } from '@tanstack/react-query'
import type { QueryParam } from './log-filters'
import type { LogIdentity } from '@/features/logs/filters/log-identity'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import { skipToken } from '@tanstack/react-query'
import { APP_PAGE_LIMIT } from '@/config'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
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

// The detail GET writes the first read receipt, but only the list returns its timestamp.
// Run this on the request, so switching rows before the response arrives still refreshes the list.
function withReadReceipt<TData extends { id: string }, TOptions extends object>(
  options: TOptions & { queryFn: QueryFunction<TData> },
  listKey: QueryKey,
) {
  return {
    ...options,
    queryFn: async (context: QueryFunctionContext) => {
      const detail = await options.queryFn(context)
      void invalidateQueryKeys(context.client, [listKey], {
        predicate: ({ state }) => {
          const page = state.data as
            | ConversationWithSummaryPagination
            | ConversationPagination
            | undefined
          return !page || page.data.some((log) => log.id === detail.id && !log.read_at)
        },
      })
      return detail
    },
  }
}

export function chatDetailOptions(appId: string, conversationId: string | null) {
  const api = consoleQuery.apps.byAppId.chatConversations
  const options = api.byConversationId.get.queryOptions({
    input: conversationId
      ? { params: { app_id: appId, conversation_id: conversationId } }
      : skipToken,
  })
  return conversationId
    ? withReadReceipt(options, api.get.key({ type: 'query', input: { params: { app_id: appId } } }))
    : options
}

export function completionDetailOptions(appId: string, conversationId: string | null) {
  const api = consoleQuery.apps.byAppId.completionConversations
  const options = api.byConversationId.get.queryOptions({
    input: conversationId
      ? { params: { app_id: appId, conversation_id: conversationId } }
      : skipToken,
  })
  return conversationId
    ? withReadReceipt(options, api.get.key({ type: 'query', input: { params: { app_id: appId } } }))
    : options
}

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
  const { sort_by: _ignored, ...rest } = requestQueryParams
  const filters = toLogFilters(isChatMode ? requestQueryParams : rest, planState, timezone)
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
