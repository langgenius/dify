import type { AgentLogConversationItemResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { QueryStatus } from '@tanstack/react-query'
import type { TdHTMLAttributes, ThHTMLAttributes } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaCorner,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { useTranslation } from 'react-i18next'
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
  const tableHeaderLabels = {
    unread: t(($) => $['agentDetail.logs.table.unread']),
    title: t(($) => $['agentDetail.logs.table.title']),
    source: t(($) => $['agentDetail.logs.table.source']),
    identity: t(($) => $['table.header.endUser'], { ns: 'appLog' }),
    messageCount: t(($) => $['agentDetail.logs.table.messageCount']),
    userRate: t(($) => $['agentDetail.logs.table.userRate']),
    operationRate: t(($) => $['agentDetail.logs.table.operationRate']),
    updatedTime: t(($) => $['agentDetail.logs.table.updatedTime']),
    createdTime: t(($) => $['agentDetail.logs.table.createdTime']),
  }

  return (
    <div className="flex h-full min-w-0 flex-col overflow-hidden">
      <div className="hidden shrink-0 pe-3 lg:block">
        <table aria-hidden="true" className="w-full table-fixed border-collapse">
          <LogsTableColGroup />
          <LogsTableHeader labels={tableHeaderLabels} sort={sort} />
        </table>
      </div>

      <ScrollArea className="min-h-0 flex-1 overflow-hidden">
        <ScrollAreaViewport
          aria-label={t(($) => $['agentDetail.logs.title'])}
          role="region"
          tabIndex={0}
          className="@container overscroll-contain"
        >
          <ScrollAreaContent className="pe-3">
            <table className="w-full min-w-[56rem] table-fixed border-collapse lg:min-w-0">
              <LogsTableColGroup />
              <LogsTableHeader labels={tableHeaderLabels} sort={sort} rowClassName="lg:sr-only" />
              <AgentLogsTableBody {...bodyProps} />
            </table>
          </ScrollAreaContent>
        </ScrollAreaViewport>
        <ScrollAreaScrollbar>
          <ScrollAreaThumb />
        </ScrollAreaScrollbar>
        <ScrollAreaScrollbar orientation="horizontal" className="lg:hidden">
          <ScrollAreaThumb />
        </ScrollAreaScrollbar>
        <ScrollAreaCorner className="lg:hidden" />
      </ScrollArea>
    </div>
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
  const { t } = useTranslation(['agentV2', 'agentRoster'])
  const { t: tCommon } = useTranslation(['common'])
  const { formatTime } = useTimestamp()
  const notAvailable = t(($) => $['agentDetail.logs.notAvailable'])
  const formatLogTime = (value?: number | null) =>
    value == null
      ? notAvailable
      : formatTime(
          value,
          t(($) => $['roster.dateTimeFormat'], { ns: 'agentRoster' }),
        )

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
        logs.map((log) => {
          const isSelected = selectedLogId === log.id

          return (
            <tr
              key={log.id}
              className={cn(
                'h-10 cursor-pointer border-b border-divider-subtle hover:bg-background-default-hover',
                isSelected && 'bg-background-default-hover',
              )}
              onClick={() => onOpenLog(log)}
            >
              <td className="px-0">
                <span
                  aria-hidden
                  className={cn(
                    'mx-auto block size-1.5 rounded-full',
                    log.unread ? 'bg-util-colors-blue-blue-500' : 'bg-transparent',
                  )}
                />
                {log.unread && (
                  <span className="sr-only">{t(($) => $['agentDetail.logs.table.unread'])}</span>
                )}
              </td>
              <TableCell>
                <button
                  type="button"
                  className="block w-full truncate rounded-sm text-start system-sm-medium text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                  onClick={(event) => {
                    event.stopPropagation()
                    onOpenLog(log)
                  }}
                >
                  {log.title || notAvailable}
                  {!log.title && <span className="sr-only"> {log.conversation_id}</span>}
                </button>
              </TableCell>
              <td className="px-3">
                <LogSourceCell source={log.source} />
              </td>
              <TableCell translate="no">
                {log.end_user_id || log.account_id || notAvailable}
              </TableCell>
              <TableCell className="tabular-nums">{log.message_count}</TableCell>
              <TableCell className="text-text-quaternary">
                {formatRate(log.user_rate, notAvailable)}
              </TableCell>
              <TableCell className="text-text-quaternary">
                {formatRate(log.operation_rate, notAvailable)}
              </TableCell>
              <TableCell>{formatLogTime(log.updated_at)}</TableCell>
              <TableCell>{formatLogTime(log.created_at)}</TableCell>
            </tr>
          )
        })}
    </LogTableBody>
  )
}

function formatRate(value: number | null | undefined, fallback: string) {
  return value == null ? fallback : `${Math.round(value * 100)}%`
}

type LogsTableHeaderLabels = {
  unread: string
  title: string
  source: string
  identity: string
  messageCount: string
  userRate: string
  operationRate: string
  updatedTime: string
  createdTime: string
}

function LogsTableHeader({
  labels,
  rowClassName,
  sort,
}: {
  labels: LogsTableHeaderLabels
  rowClassName?: string
  sort: AgentLogsSort
}) {
  const sortDirection = sort.order === 'asc' ? 'ascending' : 'descending'
  return (
    <thead>
      <tr
        className={cn(
          'h-7 bg-background-section-burn system-xs-medium-uppercase text-text-tertiary',
          rowClassName,
        )}
      >
        <th scope="col" className="rounded-s-lg px-0">
          <span className="sr-only">{labels.unread}</span>
        </th>
        <TableHead>{labels.title}</TableHead>
        <TableHead>{labels.source}</TableHead>
        <TableHead>{labels.identity}</TableHead>
        <TableHead>{labels.messageCount}</TableHead>
        <TableHead>{labels.userRate}</TableHead>
        <TableHead>{labels.operationRate}</TableHead>
        <TableHead aria-sort={sort.field === 'updated_at' ? sortDirection : undefined}>
          {labels.updatedTime}
        </TableHead>
        <TableHead
          aria-sort={sort.field === 'created_at' ? sortDirection : undefined}
          className="rounded-e-lg"
        >
          {labels.createdTime}
        </TableHead>
      </tr>
    </thead>
  )
}

function LogsTableColGroup() {
  return (
    <colgroup>
      <col className="w-5" />
      <col className="w-[28%]" />
      <col className="w-[16%]" />
      <col className="w-[15%]" />
      <col className="w-[8%]" />
      <col className="w-[7%]" />
      <col className="w-[7%]" />
      <col className="w-[10%]" />
      <col className="w-[9%]" />
    </colgroup>
  )
}

function TableHead({ className, ...props }: ThHTMLAttributes<HTMLTableCellElement>) {
  return <th scope="col" className={cn('px-3 whitespace-nowrap', className)} {...props} />
}

function TableCell({ children, className, ...props }: TdHTMLAttributes<HTMLTableCellElement>) {
  return (
    <td className={cn('min-w-0 px-3 whitespace-nowrap', className)} {...props}>
      <div className="truncate">{children}</div>
    </td>
  )
}
