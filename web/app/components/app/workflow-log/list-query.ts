import type { GetAppsByAppIdWorkflowAppLogsData } from '@dify/contracts/api/console/apps/types.gen'
import type { CloudSandboxPlanState } from '../log/cloud-sandbox-retention'
import dayjs from 'dayjs'
import timezone from 'dayjs/plugin/timezone'
import utc from 'dayjs/plugin/utc'
import { omit } from 'es-toolkit/object'
import { APP_PAGE_LIMIT } from '@/config'
import { consoleQuery } from '@/service/console'
import { resolveLogTimePeriod, resolveLogTimePeriodOption } from '../log/cloud-sandbox-retention'
import { TIME_PERIOD_MAPPING } from '../log/time-period'

dayjs.extend(utc)
dayjs.extend(timezone)

type WorkflowLogStatus = NonNullable<GetAppsByAppIdWorkflowAppLogsData['query']>['status']

export type QueryParam = {
  period: string
  status?: WorkflowLogStatus | 'all'
  keyword?: string
}

export const defaultWorkflowLogQueryParams: QueryParam = { status: 'all', period: '2' }

export function buildWorkflowLogQuery({
  requestQueryParams,
  page,
  limit,
  timezone: userTimezone,
  planState,
}: {
  requestQueryParams: QueryParam
  page: number
  limit: number
  timezone?: string
  planState: CloudSandboxPlanState
}) {
  const effectivePeriod = resolveLogTimePeriod(requestQueryParams.period, planState)
  const effectiveParams = { ...requestQueryParams, period: effectivePeriod }
  const requestTimePeriod = resolveLogTimePeriodOption(
    effectiveParams.period,
    TIME_PERIOD_MAPPING[effectiveParams.period]!,
    planState,
  )

  return {
    page,
    detail: true,
    limit,
    ...(effectiveParams.status !== 'all' ? { status: effectiveParams.status } : {}),
    ...(effectiveParams.keyword ? { keyword: effectiveParams.keyword } : {}),
    ...(effectiveParams.period !== '9'
      ? {
          created_at__after: dayjs()
            .subtract(requestTimePeriod.value, 'day')
            .startOf('day')
            .tz(userTimezone)
            .format('YYYY-MM-DDTHH:mm:ssZ'),
          created_at__before: dayjs().endOf('day').tz(userTimezone).format('YYYY-MM-DDTHH:mm:ssZ'),
        }
      : {}),
    ...omit(effectiveParams, ['period', 'status']),
  }
}

/**
 * Returns the exact workflow log QueryOptions used on initial mount of the Workflow Logs page.
 */
export function getInitialWorkflowLogListQueryOptions({
  appId,
  timezone: userTimezone,
  planState,
}: {
  appId: string
  timezone?: string
  planState: CloudSandboxPlanState
}) {
  return consoleQuery.apps.byAppId.workflowAppLogs.get.queryOptions({
    input: {
      params: { app_id: appId },
      query: buildWorkflowLogQuery({
        requestQueryParams: defaultWorkflowLogQueryParams,
        page: 1,
        limit: APP_PAGE_LIMIT,
        timezone: userTimezone,
        planState,
      }),
    },
  })
}
