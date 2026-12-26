import type { ReactNode } from 'react'
import type { LastLogExportDetails, LogExportCounts, LogExportPhase } from './types'
import { Alert, AlertActions, AlertDescription, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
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
import { useEffect, useId, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import UpgradeBtn from '@/app/components/billing/upgrade-btn'
import { describeRequestError } from '@/service/request-error-message'
import { LogExportProgressBar } from './progress-bar'
import { useLogExportProgressDisplay } from './use-log-export'
import { formatLocalizedDateTime } from './utils'

function formatList(items: string[], locale: string) {
  return new Intl.ListFormat(locale, { style: 'short', type: 'conjunction' }).format(items)
}

function LastLogExport({
  task,
  onDownload,
  downloading,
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
      className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2.5 rounded-xl bg-background-section p-3"
    >
      <div className="min-w-0 flex-1 space-y-0.5">
        <p id={headingId} className="system-xs-regular text-text-tertiary">
          {processing ? t(($) => $['export.inProgress'], { ns: 'appLog' }) : title}
        </p>
        {(summaryParts.length > 0 || (identities.length === 0 && sources.length === 0)) && (
          <p className="system-sm-semibold wrap-anywhere text-text-secondary">
            {summaryParts.length > 0
              ? formatList(summaryParts, intlLocale)
              : t(($) => $['export.all'], { ns: 'appLog' })}
          </p>
        )}
        {sources.length > 0 && (
          <p className="system-xs-regular wrap-anywhere text-text-secondary">
            {formatList(sources, intlLocale)}
          </p>
        )}
        {identities.length > 0 && (
          <p className="system-xs-regular wrap-anywhere text-text-secondary">
            {formatList(identities, intlLocale)}
          </p>
        )}
        {status === 'ready' && (writtenRows != null || expiresAt) && (
          <p className="system-xs-regular text-text-tertiary">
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
          <p className="system-xs-regular text-text-tertiary">
            {t(($) => $['export.progressQueued'], { ns: 'appLog' })}
          </p>
        )}
        {progressSummary && (
          <p className="system-xs-regular text-text-tertiary">{progressSummary}</p>
        )}
        {status === 'failed' && (
          <p className="system-xs-regular text-text-destructive">
            {t(($) => $['export.lastFailed'], { ns: 'appLog' })}
          </p>
        )}
        {status === 'canceled' && (
          <p className="system-xs-regular text-text-tertiary">
            {t(($) => $['export.canceled'], { ns: 'appLog' })}
          </p>
        )}
      </div>
      {status === 'ready' && onDownload && (
        <Button
          type="button"
          size="sm"
          variant="secondary"
          className="shrink-0"
          loading={downloading}
          onClick={onDownload}
        >
          <span className="i-ri-download-line size-3.5" aria-hidden />
          {t(($) => $['operation.download'], { ns: 'common' })}
        </Button>
      )}
      {onViewProgress && (
        <Button
          type="button"
          size="sm"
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
        {requiresUpgrade && <LogUpgradeNotice action="export" />}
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
  )
}

export function LogDialogHeader({
  appName,
  canDelete = false,
  submitting,
  progressTaskId,
}: {
  appName: string
  canDelete?: boolean
  submitting: boolean
  progressTaskId?: string
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const titleRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (progressTaskId) titleRef.current?.focus()
  }, [progressTaskId])

  return (
    <DialogHeader>
      <DialogTitle ref={titleRef} tabIndex={-1}>
        {t(($) => $[canDelete ? 'management.title' : 'export.title'], { ns: 'appLog' })}
      </DialogTitle>
      <DialogDescription className={!canDelete && progressTaskId ? 'sr-only' : undefined}>
        {canDelete || progressTaskId
          ? appName
          : t(($) => $['export.subtitle'], { ns: 'appLog', appName })}
      </DialogDescription>
      <DialogHeaderCloseButton
        aria-label={t(($) => $['operation.close'], { ns: 'common' })}
        disabled={submitting}
      />
    </DialogHeader>
  )
}

export function LogExportTrigger({
  disabled,
  canDelete,
}: {
  disabled: boolean
  canDelete: boolean
}) {
  const { t } = useTranslation(['appLog'])
  return (
    <DialogTrigger render={<Button variant="secondary" disabled={disabled} />}>
      <span
        className={canDelete ? 'i-ri-file-list-3-line size-4' : 'i-ri-download-2-line size-4'}
        aria-hidden
      />
      {t(($) => $[canDelete ? 'management.title' : 'export.title'], { ns: 'appLog' })}
    </DialogTrigger>
  )
}

export function LogUpgradeNotice({ action }: { action: 'export' | 'delete' }) {
  const { t } = useTranslation(['appLog'])
  return (
    <Alert type="info" role="note">
      <AlertTitle>
        {t(($) => $[action === 'delete' ? 'deletion.upgradeTitle' : 'export.upgradeTitle'])}
      </AlertTitle>
      {action === 'export' && (
        <AlertDescription>{t(($) => $['export.upgradeDescription'])}</AlertDescription>
      )}
      <AlertActions>
        <UpgradeBtn
          size="custom"
          className="ms-auto h-8 rounded-lg px-2"
          loc={action === 'delete' ? 'logs-delete' : 'logs-export'}
        />
      </AlertActions>
    </Alert>
  )
}
