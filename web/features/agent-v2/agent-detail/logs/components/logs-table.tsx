import type {
  AgentLogConversationItemResponse,
  AgentLogListResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import type { DrawerHandle } from '@langgenius/dify-ui/drawer'
import { DrawerTrigger } from '@langgenius/dify-ui/drawer'
import { useTranslation } from 'react-i18next'
import {
  LogCellPlaceholder,
  LogCellText,
  LogColumnHeader,
  LogRateCell,
  LogTable,
  LogTableHead,
  LogTableRow,
  LogTitleButton,
  LogUnreadCell,
} from '@/features/logs/log-table'
import { LogTableBody } from '@/features/logs/log-table-body'
import useTimestamp from '@/hooks/use-timestamp'
import { getAgentLogEndUser } from '../log-filters'
import { AgentLogsEmpty } from './logs-empty'
import { LogSourceCell } from './source-cell'

export type AgentLogsSort = {
  field: 'created_at' | 'updated_at'
  order: 'asc' | 'desc'
}

type AgentLogsTableBodyProps = {
  agentId: string
  logs: AgentLogListResponse | undefined
  isPending: boolean
  isPlaceholderData: boolean
  selectedLogId?: string
  logDrawer: DrawerHandle<AgentLogConversationItemResponse>
  onSelectLog: (log: AgentLogConversationItemResponse) => void
  isError?: boolean
  onRefresh: () => void
}

export function AgentLogsTable({
  sort,
  ...bodyProps
}: AgentLogsTableBodyProps & { sort: AgentLogsSort }) {
  const { t } = useTranslation(['agentV2', 'appLog'])
  const sortDirection = sort.order === 'asc' ? 'ascending' : 'descending'

  return (
    <LogTable
      label={t(($) => $.title, { ns: 'appLog' })}
      className="min-w-288"
      page={bodyProps.logs?.page}
      limit={bodyProps.logs?.limit}
    >
      <LogsTableColGroup />
      <LogTableHead>
        <th scope="col" className="px-0">
          <span className="sr-only">{t(($) => $['table.unread'], { ns: 'appLog' })}</span>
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
  logs: response,
  isPending,
  isPlaceholderData,
  selectedLogId,
  logDrawer,
  onSelectLog,
  isError,
  onRefresh,
}: AgentLogsTableBodyProps) {
  const logs = response?.data ?? []
  const { t } = useTranslation(['agentV2', 'appLog'])
  const { formatTime } = useTimestamp()
  const unreadLabel = t(($) => $['table.unread'], { ns: 'appLog' })
  const dateTimeFormat = t(($) => $.dateTimeFormat, { ns: 'appLog' })
  const formatLogTime = (value?: number | null) =>
    value == null ? <LogCellPlaceholder /> : formatTime(value, dateTimeFormat)

  return (
    <LogTableBody
      columns={9}
      isPending={isPending}
      isEmpty={logs.length === 0}
      isError={isError}
      onRetry={onRefresh}
      isPlaceholderData={isPlaceholderData}
      empty={<AgentLogsEmpty agentId={agentId} />}
    >
      {logs.map((log) => (
        <LogTableRow key={log.id} selected={selectedLogId === log.id}>
          <LogUnreadCell label={log.unread ? unreadLabel : undefined} />
          <td>
            <LogTitleButton
              value={log.title}
              fallbackId={log.conversation_id}
              render={
                <DrawerTrigger handle={logDrawer} payload={log} onClick={() => onSelectLog(log)} />
              }
            />
          </td>
          <td>
            <LogSourceCell source={log.source} />
          </td>
          <td translate="no">
            <LogCellText value={getAgentLogEndUser(log)?.label || log.account_id} />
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
