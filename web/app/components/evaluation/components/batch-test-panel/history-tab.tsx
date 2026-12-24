import type { EvaluationRunResponse } from '@dify/contracts/api/console/evaluate-target-type/types.gen'
import type { EvaluationResourceProps } from '../../types'
import { cn } from '@langgenius/dify-ui/cn'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Pagination,
  PaginationContent,
  PaginationNavigation,
  PaginationNext,
  PaginationPageJump,
  PaginationPageList,
  PaginationPrevious,
} from '@/app/components/base/pagination'
import { toast } from '@/app/notifications'
import useTimestamp from '@/hooks/use-timestamp'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { downloadUrl } from '@/utils/download'
import { getEvaluationFile, useEvaluationActions, useEvaluationLogsQuery } from '../../queries'
import { useEvaluationResource, useEvaluationStore } from '../../store'
import PipelineResultsDialog from '../pipeline/pipeline-results-dialog'

const PAGE_SIZE = 16
const LOADING_ROW_IDS = ['1', '2', '3', '4', '5', '6']
// Several runs a day are common, so include the time to tell them apart.
const CREATED_AT_FORMAT = 'YYYY-MM-DD HH:mm'

type FormatTimestamp = (value: number, format: string) => string

const STATUS_ICON_CLASS_NAMES: Record<string, string> = {
  pending: 'i-ri-time-line text-text-tertiary',
  running: 'i-ri-loader-4-line animate-spin text-text-accent',
  completed: 'i-ri-checkbox-circle-fill text-util-colors-green-green-600',
  partiallyFailed: 'i-ri-error-warning-fill text-text-warning-secondary',
  failed: 'i-ri-close-circle-fill text-text-destructive',
  notCompleted: 'i-ri-alert-fill text-text-destructive',
  cancelled: 'i-ri-forbid-2-line text-text-tertiary',
}

// A run the backend marks failed stopped before finishing, which differs from a finished run
// whose rows all failed. A finished run can still have failed rows; surface that too.
const getDisplayStatus = (record: EvaluationRunResponse) => {
  if (record.status === 'failed') return 'notCompleted'
  if (record.status !== 'completed' || record.failed_items <= 0) return record.status
  if (record.total_items > 0 && record.failed_items >= record.total_items) return 'failed'
  return 'partiallyFailed'
}

const formatCreatedAt = (createdAt: number | null | undefined, formatTime: FormatTimestamp) => {
  if (createdAt == null) return '-'

  return formatTime(createdAt, CREATED_AT_FORMAT)
}

const HistoryTab = ({ resourceType, resourceId }: EvaluationResourceProps) => {
  const { t } = useTranslation(['evaluation'])
  const describeRequestError = useRequestErrorDescriber()
  const { formatTime } = useTimestamp()
  const { data: membersData } = useQuery(
    consoleQuery.workspaces.current.members.get.queryOptions({ input: {} }),
  )
  const [page, setPage] = useState(0)
  const [previewRunId, setPreviewRunId] = useState<string | null>(null)
  const [previewOpen, setPreviewOpen] = useState(false)
  const previewTriggerRef = useRef<HTMLElement | null>(null)
  const hasResultsPreview = resourceType !== 'snippets'
  const resource = useEvaluationResource(resourceType, resourceId)
  const setSelectedRunId = useEvaluationStore((state) => state.setSelectedRunId)
  const logsQuery = useEvaluationLogsQuery(
    { resourceType, resourceId },
    { page: page + 1, pageSize: PAGE_SIZE },
  )
  const evaluationActions = useEvaluationActions({ resourceType, resourceId })
  const fileDownloadMutation = useMutation({
    meta: { errorToast: false },
    mutationFn: async (fileId: string) => {
      const fileInfo = await getEvaluationFile({ resourceType, resourceId }, fileId)
      downloadUrl({ url: fileInfo.download_url, fileName: fileInfo.name })
    },
    onError: (error) =>
      toast.error(
        describeRequestError(
          error,
          t(($) => $['history.actions.downloadFailed']),
        ),
      ),
  })
  const records = useMemo(() => logsQuery.data?.data ?? [], [logsQuery.data?.data])
  const memberNameById = useMemo(() => {
    return new Map((membersData?.accounts ?? []).map((member) => [member.id, member.name]))
  }, [membersData?.accounts])
  const statusLabels: Record<string, string> = {
    pending: t(($) => $['history.status.pending']),
    running: t(($) => $['history.status.running']),
    completed: t(($) => $['history.status.completed']),
    partiallyFailed: t(($) => $['history.status.partiallyFailed']),
    failed: t(($) => $['history.status.failed']),
    notCompleted: t(($) => $['history.status.notCompleted']),
    cancelled: t(($) => $['history.status.cancelled']),
  }
  const getStatusDescription = (record: EvaluationRunResponse) => {
    const status = getDisplayStatus(record)
    const label = statusLabels[status] ?? status
    return record.error ? `${label}: ${record.error}` : label
  }
  const total = logsQuery.data?.total ?? 0
  const isInitialLoading = logsQuery.isLoading && !logsQuery.data

  useEffect(() => {
    if (hasResultsPreview || resource.selectedRunId) return

    const firstRunId = records[0]?.id
    if (firstRunId) setSelectedRunId(resourceType, resourceId, firstRunId)
  }, [
    hasResultsPreview,
    records,
    resource.selectedRunId,
    resourceId,
    resourceType,
    setSelectedRunId,
  ])

  const handleSelectRun = (runId: string, trigger?: HTMLElement | null) => {
    previewTriggerRef.current = trigger ?? null
    setSelectedRunId(resourceType, resourceId, runId)
    if (hasResultsPreview) {
      setPreviewRunId(runId)
      setPreviewOpen(true)
    }
  }

  const handleCancel = async (record: EvaluationRunResponse) => {
    try {
      await evaluationActions.cancelRun(record.id)
      toast.success(t(($) => $['history.cancelSuccess']))
    } catch (error) {
      toast.error(
        describeRequestError(
          error,
          t(($) => $['history.cancelFailed']),
        ),
      )
    }
  }

  const handleRetry = async (record: EvaluationRunResponse) => {
    try {
      await evaluationActions.retryRun(record.id)
      setSelectedRunId(resourceType, resourceId, record.id)
      toast.success(t(($) => $['history.retrySuccess']))
    } catch (error) {
      toast.error(
        describeRequestError(
          error,
          t(($) => $['history.retryFailed']),
        ),
      )
    }
  }

  return (
    <div className="flex min-h-full flex-col">
      {/* Pull the table out by its cell padding so column text lines up with the panel title. */}
      <div className="-mx-3 min-h-0 flex-1 overflow-hidden">
        <table
          className="w-full table-fixed border-collapse overflow-hidden rounded-md"
          aria-busy={isInitialLoading || undefined}
        >
          <colgroup>
            <col className="w-[140px]" />
            <col className="w-[100px]" />
            <col className="w-[67px]" />
            <col className="w-[40px]" />
          </colgroup>
          <thead>
            <tr className="border-b border-divider-regular">
              <th className="h-7 px-3 system-xs-medium-uppercase text-text-tertiary">
                <span className="inline-flex items-center gap-0.5">
                  {t(($) => $['history.columns.time'])}
                  <span aria-hidden="true" className="i-ri-arrow-down-line h-3.5 w-3.5" />
                </span>
              </th>
              <th className="h-7 px-3 system-xs-medium-uppercase text-text-tertiary">
                {t(($) => $['history.columns.creator'])}
              </th>
              <th className="h-7 px-3 text-center system-xs-medium-uppercase text-text-tertiary">
                {t(($) => $['history.columns.status'])}
              </th>
              {/* The row menus need a column name, but a visible icon here read as a header menu. */}
              <th className="h-7 pe-1">
                <span className="sr-only">{t(($) => $['history.columns.actions'])}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {isInitialLoading &&
              LOADING_ROW_IDS.map((rowId) => (
                <tr key={rowId} className="border-b border-divider-subtle">
                  <td className="h-10 px-3">
                    <SkeletonText className="w-24 system-sm-regular" />
                  </td>
                  <td className="h-10 px-3">
                    <SkeletonText className="w-14 system-sm-regular" />
                  </td>
                  <td className="h-10 px-3">
                    <div className="flex h-10 items-center justify-center">
                      <Skeleton className="size-4 rounded-full" />
                    </div>
                  </td>
                  <td />
                </tr>
              ))}
            {!isInitialLoading &&
              records.map((record) => (
                <tr
                  key={record.id}
                  className={cn(
                    'cursor-pointer border-b border-divider-subtle hover:bg-state-base-hover',
                    record.id === resource.selectedRunId && 'bg-background-default-subtle',
                  )}
                  onClick={(event) =>
                    handleSelectRun(record.id, event.currentTarget.querySelector('button'))
                  }
                >
                  <td className="h-10 truncate px-3 system-sm-regular text-text-secondary">
                    {hasResultsPreview ? (
                      <button
                        type="button"
                        aria-label={`${t(($) => $['results.title'])} ${formatCreatedAt(record.created_at, formatTime)}`}
                        className="max-w-full truncate rounded-sm text-start outline-offset-2 outline-state-accent-solid focus-visible:outline-2 focus-visible:outline-solid"
                        onClick={(event) => {
                          event.stopPropagation()
                          handleSelectRun(record.id, event.currentTarget)
                        }}
                      >
                        {formatCreatedAt(record.created_at, formatTime)}
                      </button>
                    ) : (
                      formatCreatedAt(record.created_at, formatTime)
                    )}
                  </td>
                  <td className="h-10 truncate px-3 system-sm-regular text-text-secondary">
                    {memberNameById.get(record.created_by) ?? record.created_by}
                  </td>
                  <td className="h-10 px-3">
                    {/* Centered under the column header. */}
                    <div className="flex h-10 items-center justify-center">
                      {/* The tooltip names the status and, for failed runs, says why. */}
                      <Tooltip>
                        <TooltipTrigger
                          render={
                            <button
                              type="button"
                              aria-label={getStatusDescription(record)}
                              className="inline-flex rounded-sm outline-offset-0 outline-state-accent-solid focus-visible:outline-2 focus-visible:outline-solid"
                              onClick={(event) => event.stopPropagation()}
                            >
                              <span
                                aria-hidden="true"
                                className={cn(
                                  'inline-block h-4 w-4',
                                  STATUS_ICON_CLASS_NAMES[getDisplayStatus(record)] ??
                                    STATUS_ICON_CLASS_NAMES.pending,
                                )}
                              />
                            </button>
                          }
                        />
                        <TooltipContent className="max-w-[280px]">
                          <span className="wrap-anywhere">{getStatusDescription(record)}</span>
                        </TooltipContent>
                      </Tooltip>
                    </div>
                  </td>
                  <td className="h-10 pe-1 text-end">
                    <Menu>
                      <MenuTrigger
                        render={
                          <button
                            type="button"
                            aria-label={t(($) => $['history.actions.open'])}
                            className="inline-flex h-8 w-8 items-center justify-center rounded-md text-text-tertiary hover:bg-state-base-hover hover:text-text-secondary"
                            onClick={(event) => event.stopPropagation()}
                          >
                            <span aria-hidden="true" className="i-ri-more-2-fill h-4 w-4" />
                          </button>
                        }
                      />
                      <MenuContent className="w-[180px] rounded-lg border-[0.5px] border-components-panel-border py-1 shadow-lg">
                        {(record.status === 'pending' || record.status === 'running') && (
                          <MenuItem
                            className="gap-2"
                            disabled={evaluationActions.isCancelling}
                            onClick={(event) => {
                              event.stopPropagation()
                              void handleCancel(record)
                            }}
                          >
                            <span aria-hidden="true" className="i-ri-stop-circle-line h-4 w-4" />
                            {t(($) => $['history.actions.cancel'])}
                          </MenuItem>
                        )}
                        {record.status === 'failed' && (
                          <MenuItem
                            className="gap-2"
                            disabled={evaluationActions.isRetrying}
                            onClick={(event) => {
                              event.stopPropagation()
                              void handleRetry(record)
                            }}
                          >
                            <span aria-hidden="true" className="i-ri-restart-line h-4 w-4" />
                            {t(($) => $['history.actions.retry'])}
                          </MenuItem>
                        )}
                        <MenuItem
                          className="gap-2"
                          disabled={!record.dataset_file_id}
                          onClick={(event) => {
                            event.stopPropagation()
                            if (record.dataset_file_id)
                              fileDownloadMutation.mutate(record.dataset_file_id)
                          }}
                        >
                          <span aria-hidden="true" className="i-ri-file-download-line h-4 w-4" />
                          {t(($) => $['history.actions.downloadTestFile'])}
                        </MenuItem>
                        <MenuItem
                          className="gap-2"
                          disabled={!record.result_file_id}
                          onClick={(event) => {
                            event.stopPropagation()
                            if (record.result_file_id)
                              fileDownloadMutation.mutate(record.result_file_id)
                          }}
                        >
                          <span aria-hidden="true" className="i-ri-download-2-line h-4 w-4" />
                          {t(($) => $['history.actions.downloadResultFile'])}
                        </MenuItem>
                      </MenuContent>
                    </Menu>
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
        {!isInitialLoading && records.length === 0 && (
          <div className="mt-4 rounded-2xl border border-dashed border-divider-subtle px-4 py-10 text-center system-sm-regular text-text-tertiary">
            {t(($) => $['history.empty'])}
          </div>
        )}
      </div>
      {total > PAGE_SIZE && (
        <Pagination
          className="px-0 py-3"
          page={page + 1}
          totalPages={Math.ceil(total / PAGE_SIZE)}
          onPageChange={(nextPage) => setPage(nextPage - 1)}
        >
          <PaginationContent>
            <PaginationNavigation>
              <PaginationPrevious />
              <PaginationPageJump />
              <PaginationNext />
            </PaginationNavigation>
            <PaginationPageList />
          </PaginationContent>
        </Pagination>
      )}
      {hasResultsPreview && (
        <PipelineResultsDialog
          resourceType={resourceType}
          resourceId={resourceId}
          runId={previewRunId}
          open={previewOpen}
          onOpenChange={setPreviewOpen}
          finalFocus={previewTriggerRef}
        />
      )}
    </div>
  )
}

export default HistoryTab
