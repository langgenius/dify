import type { ReactNode } from 'react'
import type { LastLogExportDetails, LogExportCounts, LogExportPhase } from './types'
import { Alert, AlertActions, AlertDescription, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  DialogBody,
  DialogClose,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
  DialogTrigger,
} from '@langgenius/dify-ui/dialog'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import UpgradeBtn from '@/app/components/billing/upgrade-btn'
import { describeRequestError } from '@/service/request-error-message'
import { LogExportProgressBar } from './progress-bar'
import { useLogExportProgressDisplay } from './use-log-export'

function formatLocalizedDateTime(value: string, locale: string, timezone: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat(locale, {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone: timezone,
  }).format(date)
}

function formatList(items: string[], locale: string) {
  return new Intl.ListFormat(locale, { style: 'short', type: 'conjunction' }).format(items)
}

function LastLogExport({
  task,
  fileUrl,
  start,
  end,
  keyword,
  statusLabel,
  identities,
  sources = [],
  onViewProgress,
  timezone,
}: LastLogExportDetails & { timezone: string }) {
  const { t } = useTranslation(['appLog', 'common'])
  const intlLocale = useLocale()
  const headingId = useId()
  const { status, expires_at: expiresAt } = task
  const writtenRows = task.progress?.rows_written
  const processing = status === 'processing'
  const { percentage, percentageLabel, rows } = useLogExportProgressDisplay(task)
  const title = t(($) => $['export.last'], { ns: 'appLog' })
  const startLabel = start ? formatLocalizedDateTime(start, intlLocale, timezone) : undefined
  const endLabel = end ? formatLocalizedDateTime(end, intlLocale, timezone) : undefined

  let range: string | undefined
  if (startLabel && endLabel) {
    range = t(($) => $['export.lastRange'], { ns: 'appLog', start: startLabel, end: endLabel })
  } else if (startLabel) {
    range = t(($) => $['export.lastFrom'], { ns: 'appLog', start: startLabel })
  } else if (endLabel) {
    range = t(($) => $['export.lastUntil'], { ns: 'appLog', end: endLabel })
  }

  const summaryParts = [
    range,
    keyword ? t(($) => $['export.lastSearch'], { ns: 'appLog', keyword }) : undefined,
    statusLabel,
  ].filter((part): part is string => Boolean(part))

  let progressSummary: string | undefined
  if (processing) {
    const stage = task.progress?.stage
    const detail =
      stage === 'uploading'
        ? t(($) => $['export.progressUploading'], { ns: 'appLog' })
        : stage === 'writing'
          ? rows
          : t(($) => $['export.progressPreparing'], { ns: 'appLog' })
    progressSummary = [percentageLabel, detail].filter(Boolean).join(' · ')
  }

  return (
    <div
      role="group"
      aria-labelledby={headingId}
      className={cn(
        'flex flex-wrap items-center justify-between gap-x-3 gap-y-2.5',
        processing
          ? 'rounded-xl bg-background-section p-3'
          : 'rounded-lg bg-background-section-burn px-3 py-2.5',
      )}
    >
      <div className={cn('min-w-0 flex-1', processing ? 'space-y-0.5' : 'space-y-1')}>
        <p
          id={headingId}
          className={
            processing
              ? 'system-xs-regular text-text-tertiary'
              : 'system-sm-medium text-text-primary'
          }
        >
          {processing ? t(($) => $['export.inProgress'], { ns: 'appLog' }) : title}
        </p>
        {(summaryParts.length > 0 || (identities.length === 0 && sources.length === 0)) && (
          <p
            className={cn(
              'wrap-anywhere text-text-secondary',
              processing ? 'system-sm-semibold' : 'system-sm-regular',
            )}
          >
            {summaryParts.length > 0
              ? formatList(summaryParts, intlLocale)
              : t(($) => $['export.all'], { ns: 'appLog' })}
          </p>
        )}
        {sources.length > 0 && (
          <p className="system-sm-regular wrap-anywhere text-text-secondary">
            {formatList(sources, intlLocale)}
          </p>
        )}
        {identities.length > 0 && (
          <p className="system-sm-regular wrap-anywhere text-text-secondary">
            {formatList(identities, intlLocale)}
          </p>
        )}
        {status === 'ready' && (writtenRows != null || expiresAt) && (
          <p className="system-sm-regular text-text-tertiary">
            {writtenRows != null && (
              <span>
                {t(($) => $['export.previewRowCount'], { ns: 'appLog', count: writtenRows })}
              </span>
            )}
            {writtenRows != null && expiresAt && ' · '}
            {expiresAt && (
              <span>
                {t(($) => $['export.expiresAt'], {
                  ns: 'appLog',
                  date: formatLocalizedDateTime(expiresAt, intlLocale, timezone),
                })}
              </span>
            )}
          </p>
        )}
        {status === 'pending' && (
          <p className="system-sm-regular text-text-secondary">
            {t(($) => $['export.progressQueued'], { ns: 'appLog' })}
          </p>
        )}
        {progressSummary && (
          <p className="system-xs-regular text-text-tertiary">{progressSummary}</p>
        )}
        {status === 'failed' && (
          <p className="system-sm-regular text-text-destructive">
            {t(($) => $['export.lastFailed'], { ns: 'appLog' })}
          </p>
        )}
        {status === 'canceled' && (
          <p className="system-sm-regular text-text-secondary">
            {t(($) => $['export.canceled'], { ns: 'appLog' })}
          </p>
        )}
      </div>
      {status === 'ready' && fileUrl && (
        <a
          href={fileUrl}
          className={cn(buttonVariants({ size: 'small', variant: 'secondary' }), 'shrink-0')}
        >
          <span className="i-ri-download-line size-3.5" aria-hidden />
          {t(($) => $['operation.download'], { ns: 'common' })}
        </a>
      )}
      {onViewProgress && (
        <Button
          type="button"
          size="small"
          variant="secondary"
          className="shrink-0"
          onClick={onViewProgress}
        >
          {t(($) => $['export.viewProgress'], { ns: 'appLog' })}
        </Button>
      )}
      {processing && (
        <LogExportProgressBar percentage={percentage} rows={rows} className="w-full shrink-0" />
      )}
    </div>
  )
}

export function LogExportFiltersForm({
  appName,
  timezone,
  phase,
  taskInProgress,
  submitting,
  pendingPreview,
  counts,
  previewDescription,
  latestError,
  createError,
  lastExport,
  onSubmit,
  onRetryStatus,
  children,
}: {
  appName: string
  timezone: string
  phase: LogExportPhase
  taskInProgress: boolean
  submitting: boolean
  pendingPreview: boolean
  counts: LogExportCounts | undefined
  previewDescription: string
  latestError: unknown
  createError: unknown
  lastExport: LastLogExportDetails | null
  onSubmit: () => void
  onRetryStatus: () => void
  children: ReactNode
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const { t: tRequestErrors } = useTranslation(['requestErrors'])

  const retryMode = phase === 'retry-status'
  const requiresUpgrade = phase === 'upgrade'
  const noMatches = phase === 'selecting' && !pendingPreview && counts?.rows === 0
  const canExport = phase === 'selecting' && !pendingPreview && !noMatches
  const title = t(($) => $['export.title'], { ns: 'appLog' })
  const closeLabel = t(($) => $['operation.close'], { ns: 'common' })
  const cancelLabel = t(($) => $['operation.cancel'], { ns: 'common' })

  let actionLabel: string = t(($) => $['export.submit'], { ns: 'appLog' })
  if (submitting) actionLabel = t(($) => $['operation.exporting'], { ns: 'common' })
  else if (retryMode) actionLabel = t(($) => $['operation.retry'], { ns: 'common' })

  const countParts: string[] = []
  if (counts) {
    if (counts.logs != null)
      countParts.push(t(($) => $['export.previewLogCount'], { ns: 'appLog', count: counts.logs }))
    if (counts.conversations != null) {
      countParts.push(
        t(($) => $['export.previewConversationCount'], {
          ns: 'appLog',
          count: counts.conversations,
        }),
      )
    }
    const rowCountKey =
      counts.rowUnit === 'runs'
        ? 'export.previewRunCount'
        : counts.rowUnit === 'messages'
          ? 'export.previewMessageCount'
          : 'export.previewRowCount'
    countParts.push(t(($) => $[rowCountKey], { ns: 'appLog', count: counts.rows }))
  }
  const countSummary = countParts.join(' · ')

  const showDescription = phase === 'selecting' && (pendingPreview || counts != null)
  const description = noMatches
    ? t(($) => $['export.noMatchesDescription'], { ns: 'appLog' })
    : previewDescription

  let summary: string
  if (submitting) summary = t(($) => $['operation.exporting'], { ns: 'common' })
  else if (phase === 'checking' || pendingPreview)
    summary = t(($) => $['export.loading'], { ns: 'appLog' })
  else if (noMatches) summary = t(($) => $['export.noMatches'], { ns: 'appLog' })
  else summary = countSummary || t(($) => $['export.previewUnavailable'], { ns: 'appLog' })

  let errorMessage: string | undefined
  if (retryMode) {
    errorMessage = describeRequestError(latestError, {
      t: tRequestErrors,
      fallback: t(($) => $['export.statusFailed'], { ns: 'appLog' }),
    })
  } else if (createError != null) {
    errorMessage = describeRequestError(createError, {
      t: tRequestErrors,
      fallback: t(($) => $['export.failed'], { ns: 'appLog' }),
    })
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{title}</DialogTitle>
        <DialogDescription>
          {t(($) => $['export.subtitle'], { ns: 'appLog', appName })}
        </DialogDescription>
        <DialogHeaderCloseButton aria-label={closeLabel} disabled={submitting} />
      </DialogHeader>
      <form
        className="contents"
        onSubmit={(event) => {
          event.preventDefault()
          if (retryMode) onRetryStatus()
          else if (canExport) onSubmit()
        }}
      >
        <DialogBody className="space-y-4">
          {errorMessage && (
            <Alert type="error">
              <AlertTitle>{errorMessage}</AlertTitle>
            </Alert>
          )}
          <div className="min-w-0 space-y-4">{children}</div>
          {requiresUpgrade && <LogExportUpgradeNotice />}
          {!requiresUpgrade && !taskInProgress && !retryMode && (
            <div className="min-h-14 space-y-0.5 rounded-xl bg-background-section p-3">
              <p role="status" className="system-sm-semibold text-text-secondary">
                {summary}
              </p>
              {showDescription && (
                <p className="system-xs-regular text-text-tertiary">{description}</p>
              )}
            </div>
          )}
          {lastExport && <LastLogExport {...lastExport} timezone={timezone} />}
        </DialogBody>
        <DialogFooter>
          <DialogClose disabled={submitting} render={<Button type="button" variant="secondary" />}>
            {submitting || phase === 'checking' || taskInProgress ? closeLabel : cancelLabel}
          </DialogClose>
          <Button
            type="submit"
            variant="primary"
            disabled={!retryMode && !canExport}
            loading={submitting}
          >
            {actionLabel}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}

export function LogExportTrigger({ disabled }: { disabled: boolean }) {
  const { t } = useTranslation(['appLog'])
  return (
    <DialogTrigger render={<Button variant="secondary" disabled={disabled} />}>
      <span className="i-ri-download-2-line size-4" aria-hidden />
      {t(($) => $['export.title'], { ns: 'appLog' })}
    </DialogTrigger>
  )
}

function LogExportUpgradeNotice() {
  const { t } = useTranslation(['appLog'])
  return (
    <Alert type="info">
      <AlertTitle>{t(($) => $['export.upgradeTitle'])}</AlertTitle>
      <AlertDescription>{t(($) => $['export.upgradeDescription'])}</AlertDescription>
      <AlertActions>
        <UpgradeBtn size="custom" className="ms-auto h-8 rounded-lg px-2" loc="logs-export" />
      </AlertActions>
    </Alert>
  )
}
