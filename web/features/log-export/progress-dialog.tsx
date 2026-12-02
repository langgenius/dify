import type { LogExportStatusApi, LogExportTaskStatus } from './types'
import type { LogExportCancellation } from './use-log-export'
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
  ProgressTrack,
  ProgressValue,
} from '@langgenius/dify-ui/progress'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { toIntlLocale } from './types'
import { useLogExportProgress } from './use-log-export'

export function LogExportProgressContent<
  TParams extends Record<string, string>,
  TStatusError = Error,
>({
  appName,
  byTaskId,
  params,
  initialTask,
  fileUrl,
  cancellation,
}: {
  appName: string
  byTaskId: LogExportStatusApi<TParams, TStatusError>
  params: TParams & { task_id: string }
  initialTask: LogExportTaskStatus
  fileUrl: string
  cancellation: LogExportCancellation
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const intlLocale = toIntlLocale(useLocale())
  const { task, statusError, emailNotification, retry } = useLogExportProgress({
    byTaskId,
    params,
    initialTask,
  })

  const title = t(($) => $['export.progressTitle'], { ns: 'appLog' })
  const closeLabel = t(($) => $['operation.close'], { ns: 'common' })
  const ready = !statusError && task?.status === 'ready'
  const failed = !statusError && task?.status === 'failed'
  const canceled = !statusError && task?.status === 'canceled'
  const active = !statusError && !ready && !failed && !canceled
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

  const showCancel = !statusError && task?.status === 'pending'

  let alertText: string | undefined
  if (statusError) alertText = t(($) => $['export.statusFailed'], { ns: 'appLog' })
  else if (failed) alertText = t(($) => $['export.failed'], { ns: 'appLog' })
  else if (showCancel && cancellation.failed)
    alertText = t(($) => $['export.cancelFailed'], { ns: 'appLog' })
  else if (active && emailNotification?.updateFailed)
    alertText = t(($) => $['export.emailUpdateFailed'], { ns: 'appLog' })

  return (
    <>
      <DialogHeader>
        <DialogTitle>{title}</DialogTitle>
        <DialogDescription>{appName}</DialogDescription>
        <DialogHeaderCloseButton aria-label={closeLabel} />
      </DialogHeader>
      <DialogBody className="space-y-4">
        {active || ready ? (
          <Progress
            value={percentage ?? null}
            min={0}
            max={100}
            aria-label={title}
            getAriaValueText={(formattedValue) => rows ?? formattedValue}
            className="space-y-2"
          >
            <div className="flex items-center justify-between gap-2 system-sm-medium">
              <p role="status" className="text-text-primary">
                {statusText}
              </p>
              {percentage !== undefined && (
                <ProgressValue aria-hidden>
                  {() => (percentage / 100).toLocaleString(intlLocale, { style: 'percent' })}
                </ProgressValue>
              )}
            </div>
            <ProgressTrack>
              <ProgressIndicator />
            </ProgressTrack>
            {rows && <p className="system-sm-regular text-text-secondary">{rows}</p>}
          </Progress>
        ) : (
          statusText && (
            <p role="status" className="system-sm-medium text-text-primary">
              {statusText}
            </p>
          )
        )}
        {alertText && (
          <p role="alert" className="system-sm-regular text-text-destructive">
            {alertText}
          </p>
        )}
        {active && (
          <div className="space-y-1 system-sm-regular text-text-secondary">
            <p>{t(($) => $['export.progressBackground'], { ns: 'appLog' })}</p>
            <p>{t(($) => $['export.progressDownloadLater'], { ns: 'appLog' })}</p>
          </div>
        )}
        {emailNotification && (active || (ready && emailQueued)) && (
          <div className="space-y-1 system-sm-regular text-text-secondary">
            {active && (
              <label className="flex items-center gap-2">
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
        <DialogClose render={<Button type="button" variant="secondary" />}>
          {closeLabel}
        </DialogClose>
        {statusError && (
          <Button type="button" variant="primary" onClick={retry}>
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        )}
        {ready && (
          <a href={fileUrl} download className={buttonVariants({ variant: 'primary' })}>
            {t(($) => $['operation.download'], { ns: 'common' })}
          </a>
        )}
      </DialogFooter>
    </>
  )
}
