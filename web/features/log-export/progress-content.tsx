import type {
  LogExportCancellation,
  LogExportEmailNotification,
  LogExportTaskProcedures,
  LogExportTaskStatus,
} from './types'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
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
import {
  Progress,
  ProgressIndicator,
  ProgressLabel,
  ProgressTrack,
} from '@langgenius/dify-ui/progress'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { describeRequestError } from '@/service/request-error-message'
import {
  retryLogExportTransientOnce,
  useLogExportEmailNotification,
  useLogExportProgressRefetchInterval,
} from './use-log-export'

export function LogExportProgress<TParams extends { task_id: string }, TError>({
  byTaskId,
  params,
  appName,
  initialTask,
  fileUrl,
  cancellation,
}: {
  byTaskId: LogExportTaskProcedures<TParams, TError>
  params: TParams
  appName: string
  initialTask: LogExportTaskStatus
  fileUrl?: string
  cancellation: { forTask: (params: TParams) => LogExportCancellation }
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
      fileUrl={fileUrl}
      emailNotification={emailNotification}
      cancellation={cancellation.forTask(params)}
      onRetry={() => {
        void statusQuery.refetch()
      }}
    />
  )
}

function LogExportProgressContent({
  appName,
  task,
  statusError,
  fileUrl,
  emailNotification,
  cancellation,
  onRetry,
}: {
  appName: string
  task: LogExportTaskStatus | undefined
  statusError: unknown
  fileUrl?: string
  emailNotification?: LogExportEmailNotification
  cancellation: LogExportCancellation
  onRetry: () => void
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const { t: tRequestErrors } = useTranslation(['requestErrors'])
  const intlLocale = useLocale()
  const titleRef = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    titleRef.current?.focus()
  }, [])

  const title = t(($) => $['export.title'], { ns: 'appLog' })
  const closeLabel = t(($) => $['operation.close'], { ns: 'common' })
  const hasStatusError = statusError != null
  const ready = task?.status === 'ready'
  const failed = !hasStatusError && task?.status === 'failed'
  const canceled = !hasStatusError && task?.status === 'canceled'
  const active = !hasStatusError && !ready && !failed && !canceled
  const emailQueued = emailNotification?.state === 'queued'
  const progress = task?.progress
  const written = progress?.rows_written ?? 0
  const estimate = task?.estimated_rows
  const hasEstimate = estimate != null && estimate > 0
  const uploading = progress?.stage === 'uploading'

  let percentage: number | undefined
  if (ready) percentage = 100
  else if (hasEstimate)
    percentage = uploading ? 99 : Math.min(99, Math.floor((written / estimate) * 100))

  let rows: string | undefined
  if (active && hasEstimate && !uploading) {
    rows = t(($) => $['export.progressEstimatedRows'], {
      ns: 'appLog',
      written: written.toLocaleString(intlLocale),
      total: estimate.toLocaleString(intlLocale),
    })
  } else if (progress && (ready || (active && (uploading || progress.stage === 'writing')))) {
    rows = t(($) => $['export.progressRows'], {
      ns: 'appLog',
      count: written,
      written: written.toLocaleString(intlLocale),
    })
  }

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
        <DialogHeaderCloseButton aria-label={closeLabel} />
      </DialogHeader>
      <DialogBody className="space-y-3">
        {active || ready ? (
          <div className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-2 gap-y-3">
            <p className="system-sm-medium text-text-secondary">
              <span role="status">{statusText}</span>
              {rows && <span className="system-sm-regular text-text-tertiary"> · {rows}</span>}
            </p>
            {percentage !== undefined && (
              <span
                aria-hidden
                className="system-sm-regular whitespace-nowrap text-text-tertiary tabular-nums"
              >
                {(percentage / 100).toLocaleString(intlLocale, { style: 'percent' })}
              </span>
            )}
            <Progress
              value={percentage ?? null}
              locale={intlLocale}
              getAriaValueText={rows ? () => rows : undefined}
              className="col-span-full"
            >
              <ProgressLabel className="sr-only">{title}</ProgressLabel>
              <ProgressTrack className="h-1.5 rounded-full bg-components-progress-brand-bg">
                <ProgressIndicator className="rounded-full bg-components-progress-brand-progress" />
              </ProgressTrack>
            </Progress>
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
            <Button type="button" variant={active ? 'primary' : 'secondary'} className="min-w-18" />
          }
        >
          {closeLabel}
        </DialogClose>
        {hasStatusError && (
          <Button type="button" variant={ready ? 'secondary' : 'primary'} onClick={onRetry}>
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        )}
        {ready && fileUrl && (
          <a href={fileUrl} className={buttonVariants({ variant: 'primary' })}>
            {t(($) => $['operation.download'], { ns: 'common' })}
          </a>
        )}
      </DialogFooter>
    </>
  )
}
