'use client'

import type {
  AppDetailWithSite,
  WorkflowAppLogPaginationResponse,
  WorkflowAppLogPartialResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { WorkflowLogDetails, WorkflowRunTriggeredFrom } from '@/models/log'
import {
  Drawer,
  DrawerBackdrop,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerTrigger,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import EmptyElement from '@/app/components/app/log/empty-element'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { LogRunStatus } from '@/features/logs/log-run-status'
import {
  LogCellPlaceholder,
  LogCellText,
  LogColumnHeader,
  LogTable,
  LogTableHead,
  LogTableRow,
} from '@/features/logs/log-table'
import { LogTableBody } from '@/features/logs/log-table-body'
import { logDetailTriggerProps } from '@/features/logs/log-table-utils'
import useTimestamp from '@/hooks/use-timestamp'
import DetailPanel from './detail'
import { getWorkflowLogIdentity } from './log-filters'
import TriggerByDisplay from './trigger-by-display'

type ILogs = {
  logs?: WorkflowAppLogPaginationResponse
  appDetail?: AppDetailWithSite
  isError?: boolean
  isPlaceholderData?: boolean
  onRefresh: () => void
}

const WorkflowAppLogList = ({ logs, appDetail, isError, isPlaceholderData, onRefresh }: ILogs) => {
  const { t } = useTranslation(['appLog'])
  const { formatTime } = useTimestamp()
  const dateTimeFormat = t(($) => $.dateTimeFormat)

  const [showDrawer, setShowDrawer] = useState<boolean>(false)
  const [currentLog, setCurrentLog] = useState<WorkflowAppLogPartialResponse | undefined>()

  const isWorkflow = appDetail?.mode === 'workflow'

  const onCloseDrawer = () => {
    onRefresh()
    setShowDrawer(false)
    setCurrentLog(undefined)
  }

  if (!appDetail) return <LoadingPlaceholder />

  return (
    <div className="min-h-40 min-w-0 flex-1 pt-2 pb-3">
      <Drawer
        open={showDrawer}
        modal
        swipeDirection="right"
        onOpenChange={(open) => {
          if (!open) onCloseDrawer()
        }}
      >
        <LogTable
          label={t(($) => $.title)}
          className="min-w-256 wrap-anywhere"
          page={logs?.page}
          limit={logs?.limit}
        >
          <colgroup>
            <col className="w-5" />
            <col className="w-46" />
            <col className="w-40" />
            <col className="w-28" />
            <col className="w-24" />
            <col />
            {isWorkflow && <col className="w-40" />}
          </colgroup>
          <LogTableHead>
            <td className="p-0" />
            <LogColumnHeader>
              {t(($) => $['table.header.startTime'], { ns: 'appLog' })}
            </LogColumnHeader>
            <LogColumnHeader>
              {t(($) => $['table.header.status'], { ns: 'appLog' })}
            </LogColumnHeader>
            <LogColumnHeader>
              {t(($) => $['table.header.runtime'], { ns: 'appLog' })}
            </LogColumnHeader>
            <LogColumnHeader>
              {t(($) => $['table.header.tokens'], { ns: 'appLog' })}
            </LogColumnHeader>
            <LogColumnHeader>
              {t(($) => $['table.header.endUser'], { ns: 'appLog' })}
            </LogColumnHeader>
            {isWorkflow && (
              <LogColumnHeader>
                {t(($) => $['table.header.triggered_from'], { ns: 'appLog' })}
              </LogColumnHeader>
            )}
          </LogTableHead>
          <LogTableBody
            columns={isWorkflow ? 7 : 6}
            isPending={!logs && !isError}
            isError={isError}
            onRetry={onRefresh}
            isEmpty={logs?.total === 0}
            isPlaceholderData={isPlaceholderData}
            empty={<EmptyElement appDetail={appDetail} />}
          >
            {logs?.data.map((log) => {
              const run = log.workflow_run
              return (
                <LogTableRow key={log.id} selected={currentLog?.id === log.id}>
                  <td className="whitespace-nowrap">
                    <DrawerTrigger
                      {...logDetailTriggerProps}
                      className="w-full rounded-sm text-start"
                      onClick={() => {
                        setCurrentLog(log)
                        setShowDrawer(true)
                      }}
                    >
                      {log.created_at == null ? (
                        <LogCellPlaceholder />
                      ) : (
                        formatTime(log.created_at, dateTimeFormat)
                      )}
                    </DrawerTrigger>
                  </td>
                  <td>
                    <LogRunStatus status={run?.status} />
                  </td>
                  <td className="whitespace-nowrap tabular-nums">
                    {run?.elapsed_time == null ? (
                      <LogCellPlaceholder />
                    ) : (
                      `${run.elapsed_time.toFixed(3)}s`
                    )}
                  </td>
                  <td className="tabular-nums">{run?.total_tokens ?? <LogCellPlaceholder />}</td>
                  <td translate="no">
                    <LogCellText value={getWorkflowLogIdentity(log)?.label} />
                  </td>
                  {isWorkflow && (
                    <td>
                      {run?.triggered_from ? (
                        <TriggerByDisplay
                          triggeredFrom={run.triggered_from as WorkflowRunTriggeredFrom}
                          triggerMetadata={
                            (log.details as WorkflowLogDetails | undefined)?.trigger_metadata
                          }
                        />
                      ) : (
                        <LogCellPlaceholder />
                      )}
                    </td>
                  )}
                </LogTableRow>
              )
            })}
          </LogTableBody>
        </LogTable>
        <DrawerPortal>
          <DrawerBackdrop className="sm:bg-transparent" />
          <DrawerViewport>
            <DrawerPopup className="p-0! data-[swipe-direction=right]:top-16 data-[swipe-direction=right]:right-2 data-[swipe-direction=right]:bottom-3 data-[swipe-direction=right]:h-auto data-[swipe-direction=right]:w-full data-[swipe-direction=right]:max-w-150 data-[swipe-direction=right]:rounded-xl data-[swipe-direction=right]:ring-1">
              <DrawerContent>
                <DetailPanel
                  appId={appDetail.id}
                  onClose={onCloseDrawer}
                  runID={currentLog?.workflow_run?.id || ''}
                  canReplay={
                    currentLog?.workflow_run?.triggered_from === 'app-run' ||
                    currentLog?.workflow_run?.triggered_from === 'debugging'
                  }
                />
              </DrawerContent>
            </DrawerPopup>
          </DrawerViewport>
        </DrawerPortal>
      </Drawer>
    </div>
  )
}

export default WorkflowAppLogList
