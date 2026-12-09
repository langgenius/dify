import type { WorkflowLogQuery } from './log-filters'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import { APP_PAGE_LIMIT } from '@/config'
import { consoleQuery } from '@/service/console'
import { toWorkflowLogFilters } from './log-filters'

export const defaultWorkflowLogQueryParams: WorkflowLogQuery = { status: 'all', period: '2' }

export function buildWorkflowLogQuery({
  requestQueryParams,
  page,
  limit,
  timezone,
  planState,
}: {
  requestQueryParams: WorkflowLogQuery
  page: number
  limit: number
  timezone: string
  planState: CloudSandboxPlanState
}) {
  return {
    page,
    detail: true,
    limit,
    ...toWorkflowLogFilters(requestQueryParams, planState, timezone),
  }
}

/**
 * Returns the exact workflow log QueryOptions used on initial mount of the Workflow Logs page.
 */
export function getInitialWorkflowLogListQueryOptions({
  appId,
  timezone,
  planState,
}: {
  appId: string
  timezone: string
  planState: CloudSandboxPlanState
}) {
  return consoleQuery.apps.byAppId.workflowAppLogs.get.queryOptions({
    input: {
      params: { app_id: appId },
      query: buildWorkflowLogQuery({
        requestQueryParams: defaultWorkflowLogQueryParams,
        page: 1,
        limit: APP_PAGE_LIMIT,
        timezone,
        planState,
      }),
    },
  })
}
