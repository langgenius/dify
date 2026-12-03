import type { ReactNode } from 'react'
import type { LastLogExportDetails, LogExportCounts, LogExportPhase } from './types'
import type { LogExportDialogState } from './use-log-export'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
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
import { getIntlLocale } from '@/hooks/use-timestamp'
import { describeRequestError } from '@/service/request-error-message'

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
  fileUrl,
  expiresAt,
  status,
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
  const intlLocale = getIntlLocale(useLocale())
  const headingId = useId()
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

  return (
    <div
      role="group"
      aria-labelledby={headingId}
      className="flex items-center justify-between gap-3 rounded-lg bg-background-section-burn px-3 py-2.5"
    >
      <div className="min-w-0 space-y-1">
        <p id={headingId} className="system-sm-medium text-text-primary">
          {title}
        </p>
        {(summaryParts.length > 0 || (identities.length === 0 && sources.length === 0)) && (
          <p className="system-sm-regular wrap-anywhere text-text-secondary">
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
        {status === 'ready' && expiresAt && (
          <p className="system-sm-regular text-text-tertiary">
            {t(($) => $['export.expiresAt'], {
              ns: 'appLog',
              date: formatLocalizedDateTime(expiresAt, intlLocale, timezone),
            })}
          </p>
        )}
        {status === 'pending' && (
          <p className="system-sm-regular text-text-secondary">
            {t(($) => $['export.progressQueued'], { ns: 'appLog' })}
          </p>
        )}
        {status === 'processing' && (
          <p className="system-sm-regular text-text-secondary">
            {t(($) => $['export.progressPreparing'], { ns: 'appLog' })}
          </p>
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
  const intlLocale = getIntlLocale(useLocale())

  const retryMode = phase === 'retry-status'
  const noMatches = !pendingPreview && counts?.rows === 0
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
    countParts.push(t(($) => $['export.previewRowCount'], { ns: 'appLog', count: counts.rows }))
  }
  const countSummary = countParts.length > 0 ? formatList(countParts, intlLocale) : undefined

  const showDescription = phase === 'selecting' && !noMatches && (pendingPreview || counts != null)

  let summary: string
  if (submitting) summary = t(($) => $['operation.exporting'], { ns: 'common' })
  else if (phase === 'checking' || pendingPreview)
    summary = t(($) => $['export.loading'], { ns: 'appLog' })
  else summary = countSummary ?? t(($) => $['export.previewUnavailable'], { ns: 'appLog' })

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
  } else if (noMatches && phase === 'selecting') {
    errorMessage = t(($) => $['export.noMatches'], { ns: 'appLog' })
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{title}</DialogTitle>
        <DialogDescription>{appName}</DialogDescription>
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
          <div className="min-w-0 space-y-4">{children}</div>
          {!taskInProgress && !retryMode && (
            <div className="min-h-14 space-y-1 rounded-lg bg-background-section-burn px-3 py-2.5 system-sm-regular text-text-secondary">
              <p role="status">{summary}</p>
              {showDescription && <p>{previewDescription}</p>}
            </div>
          )}
          {errorMessage && (
            <p role="alert" className="system-sm-regular text-text-destructive">
              {errorMessage}
            </p>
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

export function LogExportDialogRoot({
  state,
  planState,
  onOpen,
  filters,
  progress,
}: {
  state: LogExportDialogState
  planState: CloudSandboxPlanState
  onOpen?: () => void
  filters: ReactNode
  progress: ReactNode
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const title = t(($) => $['export.title'], { ns: 'appLog' })
  const closeLabel = t(($) => $['operation.close'], { ns: 'common' })
  const cancelLabel = t(($) => $['operation.cancel'], { ns: 'common' })

  return (
    <Dialog
      open={state.open}
      onOpenChange={(next) => {
        if (state.handleOpenChange(next) && next) onOpen?.()
      }}
      onOpenChangeComplete={state.handleOpenChangeComplete}
    >
      <DialogTrigger render={<Button variant="secondary" disabled={planState === 'pending'} />}>
        <span className="i-ri-download-2-line size-4" aria-hidden />
        {title}
      </DialogTrigger>
      <DialogContent>
        {planState === 'sandbox' ? (
          <>
            <DialogHeader>
              <DialogTitle>{t(($) => $['export.upgradeTitle'], { ns: 'appLog' })}</DialogTitle>
              <DialogDescription>
                {t(($) => $['export.upgradeDescription'], { ns: 'appLog' })}
              </DialogDescription>
              <DialogHeaderCloseButton aria-label={closeLabel} />
            </DialogHeader>
            <DialogFooter>
              <DialogClose render={<Button variant="secondary" />}>{cancelLabel}</DialogClose>
              <UpgradeBtn isShort className="shrink-0" loc="logs-export" />
            </DialogFooter>
          </>
        ) : state.progressTask ? (
          progress
        ) : planState === 'unrestricted' ? (
          filters
        ) : null}
      </DialogContent>
    </Dialog>
  )
}
