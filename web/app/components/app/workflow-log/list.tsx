'use client'

import type {
  AppDetailWithSite,
  WorkflowAppLogPaginationResponse,
  WorkflowAppLogPartialResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { WorkflowLogDetails, WorkflowRunTriggeredFrom } from '@/models/log'
import { Sheet, SheetContent, SheetTrigger } from '@langgenius/dify-ui/sheet'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import EmptyElement from '@/app/components/app/log/empty-element'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { logDetailTriggerProps } from '@/features/logs/log-detail-trigger'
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

  const closeButtonRef = useRef<HTMLButtonElement>(null)
  const [currentLogId, setCurrentLogId] = useState<string>()

  const isWorkflow = appDetail?.mode === 'workflow'

  if (!appDetail) return <LoadingPlaceholder />

  return (
    <div className="min-h-40 min-w-0 flex-1 pt-2 pb-3">
      <Sheet<WorkflowAppLogPartialResponse>
        onOpenChange={(open) => {
          if (!open) {
            setCurrentLogId(undefined)
            onRefresh()
          }
        }}
      >
        {({ payload }) => (
          <>
            <LogTable
              label={t(($) => $.title)}
              className="min-w-5xl wrap-anywhere"
              page={logs?.page}
              limit={logs?.limit}
            >
              <colgroup>
                <col className="w-46" />
                <col className="w-40" />
                <col className="w-28" />
                <col className="w-24" />
                <col />
                {isWorkflow && <col className="w-40" />}
              </colgroup>
              <LogTableHead>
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
                columns={isWorkflow ? 6 : 5}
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
                    <LogTableRow key={log.id} selected={currentLogId === log.id}>
                      <td className="whitespace-nowrap">
                        <SheetTrigger<WorkflowAppLogPartialResponse>
                          {...logDetailTriggerProps}
                          payload={log}
                          className="w-full rounded-sm text-start"
                          onClick={() => setCurrentLogId(log.id)}
                        >
                          {log.created_at == null ? (
                            <LogCellPlaceholder />
                          ) : (
                            formatTime(log.created_at, dateTimeFormat)
                          )}
                        </SheetTrigger>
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
                      <td className="tabular-nums">
                        {run?.total_tokens ?? <LogCellPlaceholder />}
                      </td>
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
            <SheetContent initialFocus={closeButtonRef} className="w-150">
              {payload && (
                <DetailPanel
                  appId={appDetail.id}
                  runID={payload.workflow_run?.id || ''}
                  closeButtonRef={closeButtonRef}
                  canReplay={
                    payload.workflow_run?.triggered_from === 'app-run' ||
                    payload.workflow_run?.triggered_from === 'debugging'
                  }
                />
              )}
            </SheetContent>
          </>
        )}
      </Sheet>
    </div>
  )
}

export default WorkflowAppLogList
