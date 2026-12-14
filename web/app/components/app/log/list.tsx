'use client'

import type {
  AppDetailWithSite,
  Conversation,
  ConversationPagination,
  ConversationWithSummary,
  ConversationWithSummaryPagination,
  FeedbackStat,
} from '@dify/contracts/api/console/apps/types.gen'
import {
  Dialog,
  DialogBackdrop,
  DialogPopup,
  DialogPortal,
  DialogTrigger,
  DialogViewport,
} from '@langgenius/dify-ui/dialog'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { parseAsString, useQueryState } from 'nuqs'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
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
import { ConversationDetail } from './conversation-detail'
import EmptyElement from './empty-element'
import { getConversationRowValues } from './list-utils'

type ConversationListItem = ConversationWithSummary | Conversation

type IConversationList = {
  logs?: ConversationWithSummaryPagination | ConversationPagination
  appDetail: AppDetailWithSite
  isError?: boolean
  isPlaceholderData?: boolean
  onRefresh: () => void
}

type StatusCount = {
  paused: number
  success: number
  failed: number
  partial_success: number
}

function positiveFeedbackRate(stats: FeedbackStat | null | undefined) {
  if (!stats) return null
  const total = stats.like + stats.dislike
  return total ? stats.like / total : null
}

const statusTdRender = (statusCount: StatusCount | null | undefined) => {
  if (!statusCount) return <LogCellPlaceholder />

  if (statusCount.paused > 0) {
    return (
      <div className="inline-flex items-center gap-1 system-xs-semibold-uppercase">
        <StatusDot status="warning" />
        <span className="text-util-colors-warning-warning-600">Pending</span>
      </div>
    )
  } else if (statusCount.partial_success + statusCount.failed === 0) {
    return (
      <div className="inline-flex items-center gap-1 system-xs-semibold-uppercase">
        <StatusDot status="success" />
        <span className="text-util-colors-green-green-600">Success</span>
      </div>
    )
  } else if (statusCount.failed === 0) {
    return (
      <div className="inline-flex items-center gap-1 system-xs-semibold-uppercase">
        <StatusDot status="success" />
        <span className="text-util-colors-green-green-600">Partial Success</span>
      </div>
    )
  } else {
    return (
      <div className="inline-flex items-center gap-1 system-xs-semibold-uppercase">
        <StatusDot status="error" />
        <span className="text-util-colors-red-red-600">
          {statusCount.failed} {`${statusCount.failed > 1 ? 'Failures' : 'Failure'}`}
        </span>
      </div>
    )
  }
}

/**
 * Conversation list component including basic information
 */
const ConversationList = ({
  logs,
  appDetail,
  isError,
  isPlaceholderData,
  onRefresh,
}: IConversationList) => {
  const { t } = useTranslation(['appLog'])
  const { formatTime } = useTimestamp()
  const [conversationIdInUrl, setConversationIdInUrl] = useQueryState(
    'conversation_id',
    parseAsString,
  )

  const popupRef = useRef<HTMLDivElement>(null)
  const isBelowSm = useMediaQuery('(width < 40rem)', {})

  const unreadLabel = t(($) => $['table.unread'], { ns: 'appLog' })
  const isChatMode = appDetail.mode !== 'completion'
  const isChatflow = appDetail.mode === 'advanced-chat'
  const activeConversationId = conversationIdInUrl
  const handleRowClick = (log: ConversationListItem) => {
    void setConversationIdInUrl(log.id, { history: 'push' })
  }
  const onCloseDialog = () => {
    onRefresh()
    void setConversationIdInUrl(null, { history: 'replace' })
  }

  const dateTimeFormat = t(($) => $.dateTimeFormat, { ns: 'appLog' })

  return (
    <div className="mt-2 min-h-0 min-w-0 flex-1">
      <Dialog
        open={!!conversationIdInUrl}
        modal={isBelowSm}
        disablePointerDismissal={!isBelowSm}
        onOpenChange={(open) => {
          if (!open) onCloseDialog()
        }}
      >
        <LogTable label={t(($) => $.title)} className="min-w-288">
          <colgroup>
            <col className="w-5" />
            <col />
            <col />
            {isChatflow && <col className="w-36" />}
            <col className={isChatMode ? 'w-26' : undefined} />
            <col className="w-24" />
            <col className="w-20" />
            <col className="w-46" />
            <col className="w-46" />
          </colgroup>
          <LogTableHead>
            <th scope="col" className="px-0">
              <span className="sr-only">{unreadLabel}</span>
            </th>
            <LogColumnHeader>
              {isChatMode
                ? t(($) => $['table.header.summary'], { ns: 'appLog' })
                : t(($) => $['table.header.input'], { ns: 'appLog' })}
            </LogColumnHeader>
            <LogColumnHeader>
              {t(($) => $['table.header.endUser'], { ns: 'appLog' })}
            </LogColumnHeader>
            {isChatflow && (
              <LogColumnHeader>
                {t(($) => $['table.header.status'], { ns: 'appLog' })}
              </LogColumnHeader>
            )}
            <LogColumnHeader>
              {isChatMode
                ? t(($) => $['table.header.messageCount'], { ns: 'appLog' })
                : t(($) => $['table.header.output'], { ns: 'appLog' })}
            </LogColumnHeader>
            <LogColumnHeader>
              {t(($) => $['table.header.userRate'], { ns: 'appLog' })}
            </LogColumnHeader>
            <LogColumnHeader>
              {t(($) => $['table.header.adminRate'], { ns: 'appLog' })}
            </LogColumnHeader>
            <LogColumnHeader>
              {t(($) => $['table.header.updatedTime'], { ns: 'appLog' })}
            </LogColumnHeader>
            <LogColumnHeader>{t(($) => $['table.header.time'], { ns: 'appLog' })}</LogColumnHeader>
          </LogTableHead>
          <LogTableBody
            columns={isChatflow ? 9 : 8}
            isPending={!logs && !isError}
            onRetry={isError ? onRefresh : undefined}
            isEmpty={logs?.total === 0}
            isPlaceholderData={isPlaceholderData}
            empty={<EmptyElement appDetail={appDetail} />}
          >
            {logs?.data.map((log) => {
              // Omit hover/focus intent prefetching on log rows: both detail GET endpoints call
              // mark_console_read (clearing unread markers on unopened logs), while chatMessages
              // uses gcTime: 0 and suspends alongside detail in ChatConversationContent.
              const { endUser, leftValue, rightValue } = getConversationRowValues({
                isChatMode,
                log,
              })
              const annotation =
                'annotation' in log && log.annotation?.content ? log.annotation : undefined
              return (
                <LogTableRow
                  key={log.id}
                  selected={activeConversationId === log.id}
                  unreadLabel={log.read_at ? undefined : unreadLabel}
                  onClick={(event) => {
                    if ((event.target as HTMLElement).closest('button, a')) return
                    event.currentTarget
                      .querySelector<HTMLButtonElement>('button[data-log-detail-trigger]')
                      ?.click()
                  }}
                >
                  <td>
                    <LogCellText
                      value={leftValue}
                      className={'annotated' in log && log.annotated ? 'bg-orange-100' : undefined}
                    />
                  </td>
                  <td>
                    <LogCellText value={endUser} />
                  </td>
                  {isChatflow && (
                    <td>{statusTdRender('status_count' in log ? log.status_count : undefined)}</td>
                  )}
                  <td>
                    <LogCellText
                      value={rightValue}
                      className={annotation ? 'bg-orange-100' : undefined}
                      note={
                        annotation && (
                          <span className="flex items-center gap-1">
                            <span aria-hidden className="i-ri-edit-fill size-3 shrink-0" />
                            {t(($) => $['detail.annotationTip'], {
                              ns: 'appLog',
                              user: annotation.account?.name || 'N/A',
                            })}
                            {annotation.created_at != null &&
                              formatTime(annotation.created_at, 'MM-DD hh:mm A')}
                          </span>
                        )
                      }
                    />
                  </td>
                  <LogRateCell rate={positiveFeedbackRate(log.user_feedback_stats)} />
                  <LogRateCell rate={positiveFeedbackRate(log.admin_feedback_stats)} />
                  <td className="whitespace-nowrap">
                    {log.updated_at == null ? (
                      <LogCellPlaceholder />
                    ) : (
                      formatTime(log.updated_at, dateTimeFormat)
                    )}
                  </td>
                  <td className="whitespace-nowrap">
                    <DialogTrigger
                      data-log-detail-trigger
                      className="w-full rounded-sm text-start"
                      onClick={(event) => {
                        event.stopPropagation()
                        handleRowClick(log)
                      }}
                    >
                      {log.created_at == null ? (
                        <LogCellPlaceholder />
                      ) : (
                        formatTime(log.created_at, dateTimeFormat)
                      )}
                    </DialogTrigger>
                  </td>
                </LogTableRow>
              )
            })}
          </LogTableBody>
        </LogTable>
        <DialogPortal>
          {isBelowSm && <DialogBackdrop />}
          <DialogViewport className="pointer-events-none">
            <DialogPopup
              ref={popupRef}
              initialFocus={popupRef}
              className="pointer-events-auto fixed inset-e-2 top-16 bottom-4 flex w-[calc(100%-1rem)] max-w-160 flex-col overflow-hidden rounded-xl bg-components-panel-bg shadow-xl outline-hidden"
            >
              <div className="flex min-h-0 flex-1 flex-col">
                <ConversationSession appDetail={appDetail} conversationId={conversationIdInUrl} />
              </div>
            </DialogPopup>
          </DialogViewport>
        </DialogPortal>
      </Dialog>
    </div>
  )
}

export default ConversationList

function ConversationSession({
  appDetail,
  conversationId,
}: {
  appDetail: AppDetailWithSite
  conversationId: string | null
}) {
  // Keep the closing conversation mounted until the Dialog finishes its exit transition.
  const [sessionId, setSessionId] = useState(conversationId)
  if (conversationId && conversationId !== sessionId) setSessionId(conversationId)
  return sessionId ? (
    <ConversationDetail key={sessionId} appDetail={appDetail} conversationId={sessionId} />
  ) : null
}
