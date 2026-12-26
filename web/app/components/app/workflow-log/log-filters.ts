import type {
  GetAppsByAppIdWorkflowAppLogsData,
  LogExportIdentityLabel,
  WorkflowAppLogPartialResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type {
  CloudSandboxPlanState,
  LogCustomDateRange,
} from '@/features/logs/filters/log-time-range'
import { useTranslation } from 'react-i18next'
import { identityKey, logIdentityFilters } from '@/features/logs/filters/log-identity'
import { logDateRange } from '@/features/logs/filters/log-time-range'
import { useLogTimeFilterOptions } from '@/features/logs/filters/log-time-range-options'

type WorkflowLogStatus = NonNullable<GetAppsByAppIdWorkflowAppLogsData['query']>['status']

export type WorkflowLogQuery = {
  period: string
  customRange?: LogCustomDateRange
  status?: WorkflowLogStatus | 'all'
  keyword?: string
  identities?: LogExportIdentityLabel[]
}

const statuses = [
  'all',
  'succeeded',
  'failed',
  'stopped',
  'partial-succeeded',
  'scheduled',
  'running',
  'paused',
] as const satisfies readonly NonNullable<WorkflowLogQuery['status']>[]

export function useWorkflowLogFilterOptions(planState: CloudSandboxPlanState) {
  const { t } = useTranslation(['appLog'])
  return {
    ...useLogTimeFilterOptions(planState),
    statuses: statuses.map((value) => ({
      value,
      label: t(($) => $[`status.${value}`], { ns: 'appLog' }),
    })),
  }
}

export type WorkflowLogFilterOptions = ReturnType<typeof useWorkflowLogFilterOptions>

export function toWorkflowLogFilters(
  { period, customRange, status, keyword, identities }: WorkflowLogQuery,
  planState: CloudSandboxPlanState,
  timezone: string,
) {
  const range = logDateRange(period, planState, timezone, customRange)
  return {
    ...(status && status !== 'all' ? { status } : {}),
    ...(keyword ? { keyword } : {}),
    ...(range && {
      created_at__after: range.start.utc().format('YYYY-MM-DDTHH:mm:ss[Z]'),
      // The inclusive upper bound covers the final microsecond of the selected day.
      created_at__before: range.end.utc().format('YYYY-MM-DDTHH:mm:ss.SSS[999Z]'),
    }),
    ...logIdentityFilters(identities),
  }
}

export function getWorkflowLogIdentity({
  created_by_end_user: endUser,
  created_by_account: account,
}: WorkflowAppLogPartialResponse): LogExportIdentityLabel | undefined {
  if (endUser)
    return { id: endUser.id, label: endUser.session_id || endUser.id, source: 'end-user' }
  if (account) return { id: account.id, label: account.name || account.id, source: 'account' }
}

export function getWorkflowLogIdentities(
  logs: WorkflowAppLogPartialResponse[],
): LogExportIdentityLabel[] {
  const identities = new Map<string, LogExportIdentityLabel>()
  for (const log of logs) {
    const identity = getWorkflowLogIdentity(log)
    if (identity) identities.set(identityKey(identity), identity)
  }
  return [...identities.values()]
}
