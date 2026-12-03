import type { GetAppsByAppIdChatConversationsData } from '@dify/contracts/api/console/apps/types.gen'
import type { CloudSandboxPlanState } from './cloud-sandbox-retention'
import dayjs from 'dayjs'
import { omit } from 'es-toolkit/object'
import { APP_PAGE_LIMIT } from '@/config'
import { consoleQuery } from '@/service/console'
import { resolveLogTimePeriod, resolveLogTimePeriodOption } from './cloud-sandbox-retention'
import { TIME_PERIOD_MAPPING } from './time-period'

type ConversationsQuery = NonNullable<GetAppsByAppIdChatConversationsData['query']>

export type QueryParam = {
  period: string
  annotation_status?: ConversationsQuery['annotation_status']
  keyword?: string
  sort_by?: ConversationsQuery['sort_by']
}

export const defaultLogQueryParams: QueryParam = {
  period: '2',
  annotation_status: 'all',
  sort_by: '-created_at',
}

export const logsStateCache = new Map<string, { queryParams: QueryParam; limit: number }>()

export function buildAppLogQuery({
  isChatMode,
  requestQueryParams,
  page,
  limit,
  planState,
}: {
  isChatMode: boolean
  requestQueryParams: QueryParam
  page: number
  limit: number
  planState: CloudSandboxPlanState
}) {
  const resolvedPeriod = resolveLogTimePeriod(requestQueryParams.period, planState)
  const effectiveParams = {
    ...requestQueryParams,
    period: resolvedPeriod,
  }
  const requestTimePeriod = resolveLogTimePeriodOption(
    effectiveParams.period,
    TIME_PERIOD_MAPPING[effectiveParams.period]!,
    planState,
  )

  return {
    page,
    limit,
    ...(effectiveParams.period !== '9'
      ? {
          start: dayjs()
            .subtract(requestTimePeriod.value, 'day')
            .startOf('day')
            .format('YYYY-MM-DD HH:mm'),
          end: dayjs().endOf('day').format('YYYY-MM-DD HH:mm'),
        }
      : {}),
    ...(isChatMode ? { sort_by: effectiveParams.sort_by } : {}),
    ...omit(effectiveParams, ['period']),
  }
}

/**
 * Returns the exact chat log QueryOptions used on initial mount of the Logs page.
 */
export function getInitialChatLogListQueryOptions({
  appId,
  planState,
}: {
  appId: string
  planState: CloudSandboxPlanState
}) {
  const cachedState = logsStateCache.get(appId)
  const query = buildAppLogQuery({
    isChatMode: true,
    requestQueryParams: cachedState?.queryParams ?? defaultLogQueryParams,
    page: 1,
    limit: cachedState?.limit ?? APP_PAGE_LIMIT,
    planState,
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
}: {
  appId: string
  planState: CloudSandboxPlanState
}) {
  const cachedState = logsStateCache.get(appId)
  const query = buildAppLogQuery({
    isChatMode: false,
    requestQueryParams: cachedState?.queryParams ?? defaultLogQueryParams,
    page: 1,
    limit: cachedState?.limit ?? APP_PAGE_LIMIT,
    planState,
  })

  return consoleQuery.apps.byAppId.completionConversations.get.queryOptions({
    input: { params: { app_id: appId }, query },
  })
}
