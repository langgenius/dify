import type { AgentLogConversationItemResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { QueryStatus } from '@tanstack/react-query'
import { Button } from '@langgenius/dify-ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'
import { showOnlyWhenTruncated } from '@/features/logs/log-cell-tooltip'
import {
  LogCellPlaceholder,
  LogCellText,
  LogColumnHeader,
  LogRateCell,
  LogTable,
  LogTableHead,
  LogTableRow,
} from '@/features/logs/log-table'
import { LogTableBody } from '@/features/logs/log-table-body'
import useTimestamp from '@/hooks/use-timestamp'
import { AgentLogsEmpty } from './logs-empty'
import { LogSourceCell } from './source-cell'

export type AgentLogsSort = {
  field: 'created_at' | 'updated_at'
  order: 'asc' | 'desc'
}

type AgentLogsTableBodyProps = {
  agentId: string
  logs: AgentLogConversationItemResponse[]
  status: QueryStatus
  isPlaceholderData: boolean
  selectedLogId?: string
  onOpenLog: (log: AgentLogConversationItemResponse) => void
  onRetry: () => void
}

export function AgentLogsTable({
  sort,
  ...bodyProps
}: AgentLogsTableBodyProps & { sort: AgentLogsSort }) {
  const { t } = useTranslation(['agentV2', 'appLog'])
  const sortDirection = sort.order === 'asc' ? 'ascending' : 'descending'

  return (
    <LogTable label={t(($) => $['agentDetail.logs.title'])} className="min-w-288">
      <LogsTableColGroup />
      <LogTableHead>
        <th scope="col" className="px-0">
          <span className="sr-only">{t(($) => $['agentDetail.logs.table.unread'])}</span>
        </th>
        <LogColumnHeader>{t(($) => $['table.header.summary'], { ns: 'appLog' })}</LogColumnHeader>
        <LogColumnHeader>{t(($) => $['agentDetail.logs.table.source'])}</LogColumnHeader>
        <LogColumnHeader>{t(($) => $['table.header.endUser'], { ns: 'appLog' })}</LogColumnHeader>
        <LogColumnHeader>
          {t(($) => $['table.header.messageCount'], { ns: 'appLog' })}
        </LogColumnHeader>
        <LogColumnHeader>{t(($) => $['table.header.userRate'], { ns: 'appLog' })}</LogColumnHeader>
        <LogColumnHeader>{t(($) => $['table.header.adminRate'], { ns: 'appLog' })}</LogColumnHeader>
        <LogColumnHeader aria-sort={sort.field === 'updated_at' ? sortDirection : undefined}>
          {t(($) => $['table.header.updatedTime'], { ns: 'appLog' })}
        </LogColumnHeader>
        <LogColumnHeader aria-sort={sort.field === 'created_at' ? sortDirection : undefined}>
          {t(($) => $['table.header.time'], { ns: 'appLog' })}
        </LogColumnHeader>
      </LogTableHead>
      <AgentLogsTableBody {...bodyProps} />
    </LogTable>
  )
}

function AgentLogsTableBody({
  agentId,
  logs,
  status,
  isPlaceholderData,
  selectedLogId,
  onOpenLog,
  onRetry,
}: AgentLogsTableBodyProps) {
  const { t } = useTranslation(['agentV2', 'appLog'])
  const { t: tCommon } = useTranslation(['common'])
  const { formatTime } = useTimestamp()
  const unreadLabel = t(($) => $['agentDetail.logs.table.unread'])
  const dateTimeFormat = t(($) => $.dateTimeFormat, { ns: 'appLog' })
  const formatLogTime = (value?: number | null) =>
    value == null ? <LogCellPlaceholder /> : formatTime(value, dateTimeFormat)

  return (
    <LogTableBody
      columns={9}
      isPending={status === 'pending'}
      isEmpty={status === 'success' && logs.length === 0}
      isPlaceholderData={isPlaceholderData}
      empty={<AgentLogsEmpty agentId={agentId} />}
    >
      {status === 'error' && (
        <tr className="h-20 border-b border-divider-subtle">
          <td colSpan={9} className="px-3 text-text-tertiary">
            <div className="flex items-center justify-start gap-2 lg:justify-center">
              <span>{t(($) => $['agentDetail.logs.loadFailed'])}</span>
              <Button variant="secondary" size="small" onClick={onRetry}>
                {tCommon(($) => $['operation.retry'])}
              </Button>
            </div>
          </td>
        </tr>
      )}
      {status === 'success' &&
        logs.map((log) => (
          <LogTableRow
            key={log.id}
            selected={selectedLogId === log.id}
            unreadLabel={log.unread ? unreadLabel : undefined}
            onClick={() => onOpenLog(log)}
          >
            <td>
              <Tooltip disabled={!log.title} onOpenChange={showOnlyWhenTruncated}>
                <TooltipTrigger
                  type="button"
                  className="block w-full truncate rounded-sm text-start system-sm-medium text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                  onClick={(event) => {
                    event.stopPropagation()
                    onOpenLog(log)
                  }}
                >
                  {log.title || <LogCellPlaceholder />}
                  {!log.title && <span className="sr-only"> {log.conversation_id}</span>}
                </TooltipTrigger>
                <TooltipContent>{log.title}</TooltipContent>
              </Tooltip>
            </td>
            <td>
              <LogSourceCell source={log.source} />
            </td>
            <td translate="no">
              <LogCellText value={log.end_user_id || log.account_id} />
            </td>
            <td className="tabular-nums">{log.message_count}</td>
            <LogRateCell rate={log.user_rate} />
            <LogRateCell rate={log.operation_rate} />
            <td className="whitespace-nowrap">{formatLogTime(log.updated_at)}</td>
            <td className="whitespace-nowrap">{formatLogTime(log.created_at)}</td>
          </LogTableRow>
        ))}
    </LogTableBody>
  )
}

function LogsTableColGroup() {
  return (
    <colgroup>
      <col className="w-5" />
      <col />
      <col className="w-28" />
      <col />
      <col className="w-26" />
      <col className="w-24" />
      <col className="w-20" />
      <col className="w-46" />
      <col className="w-46" />
    </colgroup>
  )
}
