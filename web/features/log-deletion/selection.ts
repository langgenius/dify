import type {
  ConversationAnnotationFilter,
  LogDeletionTaskResponse,
  LogExportIdentityLabel,
  WorkflowTerminalStatus,
} from '@dify/contracts/api/console/apps/types.gen'
import type { LogCustomDateRange } from '@/features/logs/filters/log-time-range'
import { logIdentityFilters } from '@/features/logs/filters/log-identity'
import { agentLogDateRange, logDateRange } from '@/features/logs/filters/log-time-range'

export type DeletionSelection = {
  period: string
  customRange?: LogCustomDateRange
  identities: LogExportIdentityLabel[]
  annotation: ConversationAnnotationFilter
  status: WorkflowTerminalStatus | 'all'
}

export function deletionFilters(
  kind: LogDeletionTaskResponse['filters']['log_kind'],
  { period, customRange, identities, annotation, status }: DeletionSelection,
  timezone: string,
  referenceTime?: number,
): LogDeletionTaskResponse['filters'] | null {
  if (!period || period === 'allTime' || (period === 'custom' && !customRange)) return null
  const range =
    period === 'last7days' || period === 'last30days'
      ? agentLogDateRange(period, timezone, referenceTime)
      : logDateRange(period, 'unrestricted', timezone, customRange)
  if (!range || !range.start.isValid() || !range.end.isValid() || range.start.isAfter(range.end))
    return null

  const start = range.start.toISOString()
  // Include the last microsecond of the selected day or minute on the server.
  const end = range.end.toISOString().replace('.999Z', '.999999Z')
  const { account_ids = [], end_user_ids = [] } = logIdentityFilters(identities)
  const users = { account_ids, end_user_ids }
  switch (kind) {
    case 'conversation':
      return { log_kind: kind, start, end, ...users, annotation_status: annotation }
    case 'agent':
      return { log_kind: kind, start, end, ...users }
    case 'workflow':
      return {
        log_kind: kind,
        created_at__after: start,
        created_at__before: end,
        ...users,
        status: status === 'all' ? null : status,
      }
  }
}
