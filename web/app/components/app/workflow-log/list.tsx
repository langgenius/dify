'use client'

import type {
  AppDetailWithSite,
  WorkflowAppLogPaginationResponse,
  WorkflowAppLogPartialResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { WorkflowLogDetails, WorkflowRunTriggeredFrom } from '@/models/log'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Drawer,
  DrawerBackdrop,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerTrigger,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import EmptyElement from '@/app/components/app/log/empty-element'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { LogTableBody } from '@/features/logs/log-table-body'
import useTimestamp from '@/hooks/use-timestamp'
import DetailPanel from './detail'
import TriggerByDisplay from './trigger-by-display'

type ILogs = {
  logs?: WorkflowAppLogPaginationResponse
  appDetail?: AppDetailWithSite
  isPlaceholderData?: boolean
  onRefresh: () => void
}

const defaultValue = 'N/A'

const WorkflowAppLogList = ({ logs, appDetail, isPlaceholderData, onRefresh }: ILogs) => {
  const { t } = useTranslation(['appLog'])
  const { formatTime } = useTimestamp()

  const [showDrawer, setShowDrawer] = useState<boolean>(false)
  const [currentLog, setCurrentLog] = useState<WorkflowAppLogPartialResponse | undefined>()

  const isWorkflow = appDetail?.mode === 'workflow'

  const statusTdRender = (status?: string | null) => {
    if (status === 'succeeded') {
      return (
        <div className="inline-flex items-center gap-1 system-xs-semibold-uppercase">
          <StatusDot status="success" />
          <span className="text-util-colors-green-green-600">
            {t(($) => $['status.succeeded'], { ns: 'appLog' })}
          </span>
        </div>
      )
    }
    if (status === 'failed') {
      return (
        <div className="inline-flex items-center gap-1 system-xs-semibold-uppercase">
          <StatusDot status="error" />
          <span className="text-util-colors-red-red-600">
            {t(($) => $['status.failed'], { ns: 'appLog' })}
          </span>
        </div>
      )
    }
    if (status === 'stopped') {
      return (
        <div className="inline-flex items-center gap-1 system-xs-semibold-uppercase">
          <StatusDot status="warning" />
          <span className="text-util-colors-warning-warning-600">
            {t(($) => $['status.stopped'], { ns: 'appLog' })}
          </span>
        </div>
      )
    }
    if (status === 'paused') {
      return (
        <div className="inline-flex items-center gap-1 system-xs-semibold-uppercase">
          <StatusDot status="warning" />
          <span className="text-util-colors-warning-warning-600">
            {t(($) => $['status.paused'], { ns: 'appLog' })}
          </span>
        </div>
      )
    }
    if (status === 'scheduled') {
      return (
        <div className="inline-flex items-center gap-1 system-xs-semibold-uppercase">
          <StatusDot status="disabled" />
          <span className="text-text-secondary">
            {t(($) => $['status.scheduled'], { ns: 'appLog' })}
          </span>
        </div>
      )
    }
    if (status === 'running') {
      return (
        <div className="inline-flex items-center gap-1 system-xs-semibold-uppercase">
          <StatusDot status="normal" />
          <span className="text-util-colors-blue-light-blue-light-600">
            {t(($) => $['status.running'], { ns: 'appLog' })}
          </span>
        </div>
      )
    }
    if (status === 'partial-succeeded') {
      return (
        <div className="inline-flex items-center gap-1 system-xs-semibold-uppercase">
          <StatusDot status="success" />
          <span className="text-util-colors-green-green-600">
            {t(($) => $['status.partial-succeeded'], { ns: 'appLog' })}
          </span>
        </div>
      )
    }
  }

  const onCloseDrawer = () => {
    onRefresh()
    setShowDrawer(false)
    setCurrentLog(undefined)
  }

  if (!appDetail) return <LoadingPlaceholder />

  return (
    <div className="@container overflow-x-auto">
      <Drawer
        open={showDrawer}
        modal
        swipeDirection="right"
        onOpenChange={(open) => {
          if (!open) onCloseDrawer()
        }}
      >
        <table className="mt-2 w-full min-w-256 table-fixed border-collapse border-0 wrap-anywhere">
          <colgroup>
            <col className="w-5" />
            <col className="w-45" />
            <col className="w-40" />
            <col className="w-28" />
            <col className="w-24" />
            <col />
            {isWorkflow && <col className="w-40" />}
          </colgroup>
          <thead className="system-xs-medium-uppercase text-text-tertiary">
            <tr>
              <td className="rounded-s-lg bg-background-section-burn ps-2 pe-1"></td>
              <th className="bg-background-section-burn py-1.5 ps-3">
                {t(($) => $['table.header.startTime'], { ns: 'appLog' })}
              </th>
              <th className="bg-background-section-burn py-1.5 ps-3">
                {t(($) => $['table.header.status'], { ns: 'appLog' })}
              </th>
              <th className="bg-background-section-burn py-1.5 ps-3">
                {t(($) => $['table.header.runtime'], { ns: 'appLog' })}
              </th>
              <th className="bg-background-section-burn py-1.5 ps-3">
                {t(($) => $['table.header.tokens'], { ns: 'appLog' })}
              </th>
              <th
                className={cn(
                  'bg-background-section-burn py-1.5 ps-3',
                  !isWorkflow ? 'rounded-e-lg' : '',
                )}
              >
                {t(($) => $['table.header.user'], { ns: 'appLog' })}
              </th>
              {isWorkflow && (
                <th className="rounded-e-lg bg-background-section-burn py-1.5 ps-3">
                  {t(($) => $['table.header.triggered_from'], { ns: 'appLog' })}
                </th>
              )}
            </tr>
          </thead>
          <LogTableBody
            columns={isWorkflow ? 7 : 6}
            isPending={!logs}
            isEmpty={logs?.total === 0}
            isPlaceholderData={isPlaceholderData}
            empty={<EmptyElement appDetail={appDetail} />}
          >
            {logs?.data.map((log) => {
              const endUser = log.created_by_end_user
                ? log.created_by_end_user.session_id
                : log.created_by_account
                  ? log.created_by_account.name
                  : defaultValue
              return (
                <tr
                  key={log.id}
                  className={cn(
                    'cursor-pointer border-b border-divider-subtle hover:bg-background-default-hover',
                    currentLog?.id !== log.id ? '' : 'bg-background-default-hover',
                  )}
                  onClick={(event) => {
                    if ((event.target as HTMLElement).closest('button, a')) return
                    event.currentTarget
                      .querySelector<HTMLButtonElement>('button[data-log-detail-trigger]')
                      ?.click()
                  }}
                >
                  <td className="h-4 p-0">
                    {/* The console workflow-log response does not declare read_at yet. */}
                    {!('read_at' in log && log.read_at) && (
                      <div className="flex items-center p-3 pe-0.5">
                        <span className="inline-block size-1.5 rounded-sm bg-util-colors-blue-blue-500"></span>
                      </div>
                    )}
                  </td>
                  <td className="p-3 pe-2">
                    <DrawerTrigger
                      data-log-detail-trigger
                      className="w-full rounded-sm text-start"
                      onClick={(event) => {
                        event.stopPropagation()
                        setCurrentLog(log)
                        setShowDrawer(true)
                      }}
                    >
                      {log.created_at
                        ? formatTime(
                            log.created_at,
                            t(($) => $.dateTimeFormat, { ns: 'appLog' }) as string,
                          )
                        : defaultValue}
                    </DrawerTrigger>
                  </td>
                  <td className="p-3 pe-2">{statusTdRender(log.workflow_run?.status)}</td>
                  <td className="p-3 pe-2">
                    <div className={cn(!log.workflow_run?.elapsed_time && 'text-text-quaternary')}>
                      {`${(log.workflow_run?.elapsed_time ?? 0).toFixed(3)}s`}
                    </div>
                  </td>
                  <td className="p-3 pe-2">{log.workflow_run?.total_tokens}</td>
                  <td className="p-3 pe-2">
                    <div
                      className={cn(
                        endUser === defaultValue ? 'text-text-quaternary' : 'text-text-secondary',
                        'truncate',
                      )}
                    >
                      {endUser}
                    </div>
                  </td>
                  {isWorkflow && (
                    <td className="p-3 pe-2">
                      <TriggerByDisplay
                        triggeredFrom={log.workflow_run?.triggered_from as WorkflowRunTriggeredFrom}
                        triggerMetadata={
                          (log.details as WorkflowLogDetails | undefined)?.trigger_metadata
                        }
                      />
                    </td>
                  )}
                </tr>
              )
            })}
          </LogTableBody>
        </table>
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
