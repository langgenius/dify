import type {
  LogExportCancellation,
  LogExportEmailNotification,
  LogExportKind,
  LogExportTaskProcedures,
  LogExportTaskStatus,
} from './types'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import {
  DialogBody,
  DialogClose,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { describeRequestError } from '@/service/request-error-message'
import { useLogExportDownload } from './download'
import { LogExportProgressBar } from './progress-bar'
import { useLogExportProgressNotification } from './result-state'
import {
  retryLogExportTransientOnce,
  useLogExportEmailNotification,
  useLogExportProgressDisplay,
  useLogExportProgressRefetchInterval,
} from './use-log-export'

type LogExportRetry = {
  pending: boolean
  creating: boolean
  requiresStatusCheck: boolean
  error: unknown
  onRetry: () => void
}

export function LogExportProgress<TParams extends { task_id: string }, TError>({
  kind,
  targetId,
  workspaceId,
  byTaskId,
  params,
  open,
  appName,
  initialTask,
  cancellation,
  retryExport,
}: {
  kind: LogExportKind
  targetId: string
  workspaceId?: string
  byTaskId: LogExportTaskProcedures<TParams, TError>
  params: TParams
  open: boolean
  appName: string
  initialTask: LogExportTaskStatus
  cancellation: { forTask: (params: TParams) => LogExportCancellation }
  retryExport?: LogExportRetry
}) {
  const refetchInterval = useLogExportProgressRefetchInterval()
  const statusQuery = useQuery(
    byTaskId.get.queryOptions({
      input: { params },
      meta: { errorToast: false },
      placeholderData: initialTask,
      staleTime: 0,
      retry: retryLogExportTransientOnce,
      refetchOnWindowFocus: false,
      refetchInterval,
    }),
  )
  const downloadedTaskIdRef = useRef<string | null>(null)
  const { download, pending: downloading } = useLogExportDownload()
  const taskId = params.task_id
  useLogExportProgressNotification({
    kind,
    targetId,
    taskId,
    open,
    terminal:
      statusQuery.isFetchedAfterMount &&
      statusQuery.isSuccess &&
      !statusQuery.isPlaceholderData &&
      (statusQuery.data.status === 'ready' || statusQuery.data.status === 'failed'),
  })
  const shouldDownload =
    open &&
    statusQuery.isFetchedAfterMount &&
    statusQuery.isSuccess &&
    statusQuery.data.status === 'ready'

  useEffect(() => {
    if (!shouldDownload || !workspaceId || downloadedTaskIdRef.current === taskId) return
    downloadedTaskIdRef.current = taskId
    void download({ kind, workspaceId, appId: targetId, taskId }, { silent: true })
  }, [shouldDownload, taskId, kind, workspaceId, targetId, download])

  const emailMutation = useMutation(byTaskId.put.mutationOptions({ meta: { errorToast: false } }))
  const emailNotification = useLogExportEmailNotification({
    task: statusQuery.data,
    isPlaceholderData: statusQuery.isPlaceholderData,
    taskId: params.task_id,
    emailMutation,
    onChange: (enabled) => emailMutation.mutate({ params, body: { enabled } }),
  })

  return (
    <LogExportProgressContent
      appName={appName}
      task={statusQuery.data}
      statusError={statusQuery.isError ? statusQuery.error : null}
      downloading={downloading}
      onDownload={
        workspaceId
          ? () => {
              void download({ kind, workspaceId, appId: targetId, taskId })
            }
          : undefined
      }
      emailNotification={emailNotification}
      cancellation={cancellation.forTask(params)}
      retryExport={retryExport}
      onRetryStatus={() => {
        void statusQuery.refetch()
      }}
    />
  )
}

function LogExportProgressContent({
  appName,
  task,
  statusError,
  downloading,
  onDownload,
  emailNotification,
  cancellation,
  retryExport,
  onRetryStatus,
}: {
  appName: string
  task: LogExportTaskStatus | undefined
  statusError: unknown
  downloading: boolean
  onDownload?: () => void
  emailNotification?: LogExportEmailNotification
  cancellation: LogExportCancellation
  retryExport?: LogExportRetry
  onRetryStatus: () => void
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const { t: tRequestErrors } = useTranslation(['requestErrors'])
  const { percentage, percentageLabel, rows } = useLogExportProgressDisplay(task)
  const titleRef = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    titleRef.current?.focus()
  }, [])

  const title = t(($) => $['export.title'], { ns: 'appLog' })
  const closeLabel = t(($) => $['operation.close'], { ns: 'common' })
  const hasStatusError = statusError != null
  const ready = task?.status === 'ready'
  const failed = !hasStatusError && task?.status === 'failed'
  const failedExportRetry = failed ? retryExport : undefined
  const canceled = !hasStatusError && task?.status === 'canceled'
  const active = !hasStatusError && !ready && !failed && !canceled
  const emailQueued = emailNotification?.state === 'queued'
  const progress = task?.progress
  const uploading = progress?.stage === 'uploading'

  let statusText: string | undefined
  if (canceled) statusText = t(($) => $['export.canceled'], { ns: 'appLog' })
  else if (ready) statusText = t(($) => $['export.progressReady'], { ns: 'appLog' })
  else if (active) {
    if (task?.status === 'pending')
      statusText = t(($) => $['export.progressQueued'], { ns: 'appLog' })
    else if (uploading) statusText = t(($) => $['export.progressUploading'], { ns: 'appLog' })
    else if (progress?.stage === 'writing')
      statusText = t(($) => $['export.progressWriting'], { ns: 'appLog' })
    else statusText = t(($) => $['export.progressPreparing'], { ns: 'appLog' })
  }

  const showCancel = !hasStatusError && task?.status === 'pending'

  let alertText: string | undefined
  if (hasStatusError) {
    alertText = describeRequestError(statusError, {
      t: tRequestErrors,
      fallback: t(($) => $['export.statusFailed'], { ns: 'appLog' }),
    })
  } else if (failedExportRetry?.requiresStatusCheck || failedExportRetry?.error != null) {
    alertText = describeRequestError(failedExportRetry.error, {
      t: tRequestErrors,
      fallback: failedExportRetry.requiresStatusCheck
        ? t(($) => $['export.statusFailed'], { ns: 'appLog' })
        : t(($) => $['export.failed'], { ns: 'appLog' }),
    })
  } else if (failed) {
    alertText = t(($) => $['export.failed'], { ns: 'appLog' })
  } else if (showCancel && cancellation.error != null) {
    alertText = describeRequestError(cancellation.error, {
      t: tRequestErrors,
      fallback: t(($) => $['export.cancelFailed'], { ns: 'appLog' }),
    })
  } else if (active && emailNotification?.updateError != null) {
    alertText = describeRequestError(emailNotification.updateError, {
      t: tRequestErrors,
      fallback: t(($) => $['export.emailUpdateFailed'], { ns: 'appLog' }),
    })
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle ref={titleRef} tabIndex={-1}>
          {title}
        </DialogTitle>
        <DialogDescription className="sr-only">{appName}</DialogDescription>
        <DialogHeaderCloseButton aria-label={closeLabel} disabled={failedExportRetry?.creating} />
      </DialogHeader>
      <DialogBody className="space-y-3">
        {active || ready ? (
          <div className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-2 gap-y-3">
            <p className="system-sm-medium text-text-secondary">
              <span role="status">{statusText}</span>
              {rows && <span className="system-sm-regular text-text-tertiary"> · {rows}</span>}
            </p>
            {percentageLabel && (
              <span
                aria-hidden
                className="system-sm-regular whitespace-nowrap text-text-tertiary tabular-nums"
              >
                {percentageLabel}
              </span>
            )}
            <LogExportProgressBar
              percentage={percentage}
              rows={rows}
              indeterminateText={statusText}
              className="col-span-full"
            />
          </div>
        ) : (
          statusText && (
            <p role="status" className="system-sm-medium text-text-primary">
              {statusText}
            </p>
          )
        )}
        {alertText && (
          <p role="alert" className="system-sm-medium text-text-destructive">
            {alertText}
          </p>
        )}
        {failedExportRetry && !failedExportRetry.requiresStatusCheck && (
          <p className="system-sm-regular text-text-tertiary">
            {t(($) => $['export.retryDescription'], { ns: 'appLog' })}
          </p>
        )}
        {ready && onDownload && (
          <p className="system-sm-regular text-text-tertiary">
            <Trans
              ns="appLog"
              i18nKey={($) => $['export.progressDownloadAgain']}
              components={{
                download: (
                  <button
                    type="button"
                    aria-disabled={downloading || undefined}
                    onClick={onDownload}
                    className="rounded-sm text-text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid aria-disabled:cursor-not-allowed aria-disabled:opacity-50"
                  />
                ),
              }}
            />
          </p>
        )}
        {active && (
          <p className="system-sm-regular text-text-tertiary">
            {t(($) => $['export.progressBackground'], { ns: 'appLog' })}{' '}
            {t(($) => $['export.progressDownloadLater'], { ns: 'appLog' })}
          </p>
        )}
        {emailNotification && (active || (ready && emailQueued)) && (
          <div className="space-y-1 system-sm-regular text-text-secondary">
            {active && (
              <label className="flex items-start gap-2">
                <Checkbox
                  checked={emailNotification.state !== 'off'}
                  disabled={emailNotification.pending || emailNotification.state === 'queued'}
                  onCheckedChange={emailNotification.onChange}
                />
                <span>{t(($) => $['export.emailNotifyWhenFinished'], { ns: 'appLog' })}</span>
              </label>
            )}
            {emailQueued && <p>{t(($) => $['export.emailQueued'], { ns: 'appLog' })}</p>}
          </div>
        )}
      </DialogBody>
      <DialogFooter>
        {showCancel && (
          <Button
            type="button"
            variant="secondary"
            loading={cancellation.pending}
            onClick={cancellation.onCancel}
          >
            {t(($) => $['export.cancel'], { ns: 'appLog' })}
          </Button>
        )}
        <DialogClose
          render={
            <Button
              type="button"
              variant={active ? 'primary' : 'secondary'}
              disabled={failedExportRetry?.creating}
              className="min-w-18"
            />
          }
        >
          {closeLabel}
        </DialogClose>
        {failedExportRetry && (
          <Button
            type="button"
            variant="primary"
            loading={failedExportRetry.pending}
            onClick={failedExportRetry.onRetry}
          >
            {failedExportRetry.requiresStatusCheck
              ? t(($) => $['operation.retry'], { ns: 'common' })
              : t(($) => $['export.tryAgain'], { ns: 'appLog' })}
          </Button>
        )}
        {hasStatusError && (
          <Button type="button" variant="primary" onClick={onRetryStatus}>
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        )}
      </DialogFooter>
    </>
  )
}
