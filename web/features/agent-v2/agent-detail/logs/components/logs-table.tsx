import type { AgentLogConversationItemResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { ReactNode, TdHTMLAttributes, ThHTMLAttributes } from 'react'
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
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'
import useTimestamp from '@/hooks/use-timestamp'
import { LogSourceCell } from './source-cell'

export type AgentLogsSort = {
  field: 'created_at' | 'updated_at'
  order: 'asc' | 'desc'
}

export function AgentLogsTable({
  logs,
  isPending,
  isError,
  isSuccess,
  selectedLogId,
  sort,
  onOpenLog,
  onRetry,
}: {
  logs: AgentLogConversationItemResponse[]
  isPending: boolean
  isError: boolean
  isSuccess: boolean
  selectedLogId?: string
  sort: AgentLogsSort
  onOpenLog: (log: AgentLogConversationItemResponse) => void
  onRetry: () => void
}) {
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
          className="overscroll-contain"
        >
          <ScrollAreaContent className="pe-3">
            <table className="w-full min-w-[56rem] table-fixed border-collapse lg:min-w-0">
              <LogsTableColGroup />
              <LogsTableHeader labels={tableHeaderLabels} sort={sort} rowClassName="lg:sr-only" />
              <AgentLogsTableBody
                logs={logs}
                isPending={isPending}
                isError={isError}
                isSuccess={isSuccess}
                selectedLogId={selectedLogId}
                onOpenLog={onOpenLog}
                onRetry={onRetry}
              />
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
  logs,
  isPending,
  isError,
  isSuccess,
  selectedLogId,
  onOpenLog,
  onRetry,
}: {
  logs: AgentLogConversationItemResponse[]
  isPending: boolean
  isError: boolean
  isSuccess: boolean
  selectedLogId?: string
  onOpenLog: (log: AgentLogConversationItemResponse) => void
  onRetry: () => void
}) {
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
    <tbody className="system-sm-regular text-text-secondary">
      {isPending && <LogsSkeletonRows />}
      {isError && (
        <LogsStateRow>
          <div className="flex items-center justify-start gap-2 lg:justify-center">
            <span>{t(($) => $['agentDetail.logs.loadFailed'])}</span>
            <Button variant="secondary" size="sm" onClick={onRetry}>
              {tCommon(($) => $['operation.retry'])}
            </Button>
          </div>
        </LogsStateRow>
      )}
      {isSuccess && logs.length === 0 && (
        <LogsStateRow>{t(($) => $['agentDetail.logs.empty'])}</LogsStateRow>
      )}
      {isSuccess &&
        logs.map((log) => {
          const isSelected = selectedLogId === log.id
          const delegation = log.is_sub_agent
            ? log.caller_agent_name
              ? t(($) => $['agentDetail.logs.table.calledBy'], { name: log.caller_agent_name })
              : t(($) => $['agentDetail.logs.table.subagent'])
            : undefined
          const titleButton = (
            <button
              type="button"
              className="flex w-full items-center gap-1.5 rounded-sm text-start system-sm-medium text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
              onClick={(event) => {
                event.stopPropagation()
                onOpenLog(log)
              }}
            >
              <span className="truncate">{log.title || notAvailable}</span>
              {!log.title && <span className="sr-only"> {log.conversation_id}</span>}
              {delegation && (
                <span
                  role="img"
                  aria-label={delegation}
                  className="i-ri-node-tree size-3.5 shrink-0 text-text-quaternary"
                />
              )}
            </button>
          )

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
                {delegation ? (
                  <Tooltip>
                    <TooltipTrigger render={titleButton} />
                    <TooltipContent>{delegation}</TooltipContent>
                  </Tooltip>
                ) : (
                  titleButton
                )}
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
    </tbody>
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

function LogsStateRow({ children }: { children: ReactNode }) {
  return (
    <tr className="h-20 border-b border-divider-subtle">
      <td colSpan={9} className="px-3 text-start text-text-tertiary lg:text-center">
        {children}
      </td>
    </tr>
  )
}

function LogsSkeletonRows() {
  return (
    <>
      {Array.from({ length: 10 }, (_, index) => (
        <tr key={index} className="h-10 border-b border-divider-subtle">
          <td className="px-0">
            <span className="mx-auto block size-1.5 rounded-full bg-text-quaternary opacity-20" />
          </td>
          <td className="px-3">
            <div className="h-3 w-3/4 rounded-sm bg-text-quaternary opacity-20" />
          </td>
          <td className="px-3">
            <div className="flex items-center gap-2">
              <div className="size-5 rounded-full bg-text-quaternary opacity-20" />
              <div className="h-3 w-24 rounded-sm bg-text-quaternary opacity-20" />
            </div>
          </td>
          <td className="px-3">
            <div className="h-3 w-28 rounded-sm bg-text-quaternary opacity-20" />
          </td>
          <td className="px-3">
            <div className="h-3 w-8 rounded-sm bg-text-quaternary opacity-20" />
          </td>
          <td className="px-3">
            <div className="h-3 w-8 rounded-sm bg-text-quaternary opacity-20" />
          </td>
          <td className="px-3">
            <div className="h-3 w-8 rounded-sm bg-text-quaternary opacity-20" />
          </td>
          <td className="px-3">
            <div className="h-3 w-24 rounded-sm bg-text-quaternary opacity-20" />
          </td>
          <td className="px-3">
            <div className="h-3 w-24 rounded-sm bg-text-quaternary opacity-20" />
          </td>
        </tr>
      ))}
    </>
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
