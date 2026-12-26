import type {
  AgentLogConversationItemResponse,
  GetAgentByAgentIdLogsData,
  LogExportIdentityLabel,
} from '@dify/contracts/api/console/agent/types.gen'
import type { ConfigType } from 'dayjs'
import type { LogCustomDateRange } from '@/features/logs/filters/log-time-range'
import { logIdentityFilters } from '@/features/logs/filters/log-identity'
import { agentLogDateRange, customLogDateRange } from '@/features/logs/filters/log-time-range'

export const agentLogPeriods = ['last7days', 'last30days', 'allTime'] as const

type AgentLogFilterQuery = Pick<
  NonNullable<GetAgentByAgentIdLogsData['query']>,
  'account_ids' | 'end' | 'end_user_ids' | 'sources' | 'start'
>

export type SourceFilterValue = NonNullable<AgentLogFilterQuery['sources']>

export type AgentLogFilters = {
  period: (typeof agentLogPeriods)[number] | 'custom'
  customRange?: LogCustomDateRange
  sources: SourceFilterValue
  identities: LogExportIdentityLabel[]
}

export const defaultAgentLogFilters: AgentLogFilters = {
  period: 'last7days',
  sources: [],
  identities: [],
}

export function getAgentLogEndUser(
  log: AgentLogConversationItemResponse,
): LogExportIdentityLabel | undefined {
  if (!log.end_user_id) return
  return {
    id: log.end_user_id,
    label: log.end_user_session_id || log.end_user_id,
    source: 'end-user',
  }
}

export function toAgentLogQuery(
  { period, customRange, sources, identities }: AgentLogFilters,
  timezone: string,
  referenceTime?: ConfigType,
): AgentLogFilterQuery {
  const format = 'YYYY-MM-DD HH:mm'
  const range =
    period === 'custom' && customRange
      ? customLogDateRange(customRange, timezone)
      : agentLogDateRange(period === 'last30days' ? period : 'last7days', timezone, referenceTime)
  return {
    ...(period !== 'allTime' && {
      start: range.start.format(format),
      // Agent list queries use an exclusive end, deletion uses the inclusive bound.
      end: range.end.add(1, 'millisecond').tz(timezone).format(format),
    }),
    ...(sources.length > 0 && { sources }),
    ...logIdentityFilters(identities),
  }
}
