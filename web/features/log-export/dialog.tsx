import type { ReactNode } from 'react'
import type {
  LastLogExportDetails,
  LogExportApiNamespace,
  LogExportCounts,
  LogExportKind,
  LogExportLatestTask,
  LogExportTaskStatus,
} from './types'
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
import { useMutation } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import UpgradeBtn from '@/app/components/billing/upgrade-btn'
import { toast } from '@/app/notifications'
import { currentWorkspaceIdAtom } from '@/context/workspace-state'
import { describeRequestError } from '@/service/request-error-message'
import { LogExportProgressContent } from './progress-dialog'
import { isLogExportActive, logExportDownloadHref, toIntlLocale } from './types'
import { useLogExportFilters } from './use-log-export'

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
  const intlLocale = toIntlLocale(useLocale())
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
            {t(($) => $['archives.downloadHint.preparing'], { ns: 'appLog' })}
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
      {status === 'ready' && (
        <a
          href={fileUrl}
          download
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

function LogExportFiltersContent<
  TParams extends Record<string, string>,
  TPreviewQuery,
  TPreviewData,
  TLatestTask extends LogExportLatestTask,
  TCreateBody,
  TLatestError = Error,
  TPreviewError = Error,
  TCreateError = Error,
  TStatusError = Error,
>({
  appName,
  timezone,
  exportsApi,
  params,
  query,
  previewDescription,
  mapCounts,
  mapLastExport,
  buildCreateBody,
  renderFields,
  onSubmittingChange,
  onOpenProgress,
}: {
  appName: string
  timezone: string
  exportsApi: LogExportApiNamespace<
    TParams,
    TPreviewQuery,
    TPreviewData,
    TLatestTask,
    TCreateBody,
    TLatestError,
    TPreviewError,
    TCreateError,
    TStatusError
  >
  params: TParams
  query: TPreviewQuery
  previewDescription: string
  mapCounts: (preview: TPreviewData | undefined) => LogExportCounts | undefined
  mapLastExport: (task: TLatestTask, onViewProgress?: () => void) => LastLogExportDetails
  buildCreateBody: (counts: LogExportCounts | undefined) => TCreateBody
  renderFields: (disabled: boolean) => ReactNode
  onSubmittingChange: (submitting: boolean) => void
  onOpenProgress: (task: LogExportTaskStatus) => void
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const { t: tRequestErrors } = useTranslation(['requestErrors'])
  const intlLocale = toIntlLocale(useLocale())

  const {
    phase,
    task,
    latestError,
    submitting,
    createError,
    preview,
    pendingPreview,
    create,
    retryStatus,
  } = useLogExportFilters({
    exportsApi,
    params,
    query,
    onCreated: (created) => {
      onSubmittingChange(false)
      onOpenProgress(created)
    },
    onCreateSettled: () => onSubmittingChange(false),
  })

  const counts = mapCounts(preview)
  const retryMode = phase === 'retry-status'
  const taskInProgress = isLogExportActive(task?.status)
  const disabled = phase !== 'selecting'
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

  const lastExport =
    task && phase !== 'checking'
      ? mapLastExport(task, taskInProgress ? () => onOpenProgress(task) : undefined)
      : null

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
          if (retryMode) {
            retryStatus()
          } else if (canExport) {
            onSubmittingChange(true)
            create(buildCreateBody(counts))
          }
        }}
      >
        <DialogBody className="space-y-4">
          <div className="min-w-0 space-y-4">{renderFields(disabled)}</div>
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

export function LogExportDialog<
  TParams extends Record<string, string>,
  TPreviewQuery,
  TPreviewData,
  TLatestTask extends LogExportLatestTask,
  TCreateBody,
  TLatestError = Error,
  TPreviewError = Error,
  TCreateError = Error,
  TStatusError = Error,
>({
  kind,
  appId,
  appName,
  planState,
  timezone,
  exportsApi,
  params,
  query,
  previewDescription,
  mapCounts,
  mapLastExport,
  buildCreateBody,
  onOpen,
  renderFields,
}: {
  kind: LogExportKind
  appId: string
  appName: string
  planState: CloudSandboxPlanState
  timezone: string
  exportsApi: LogExportApiNamespace<
    TParams,
    TPreviewQuery,
    TPreviewData,
    TLatestTask,
    TCreateBody,
    TLatestError,
    TPreviewError,
    TCreateError,
    TStatusError
  >
  params: TParams
  query: TPreviewQuery
  previewDescription: string
  mapCounts: (preview: TPreviewData | undefined) => LogExportCounts | undefined
  mapLastExport: (
    task: TLatestTask,
    fileUrl: string,
    onViewProgress?: () => void,
  ) => LastLogExportDetails
  buildCreateBody: (counts: LogExportCounts | undefined) => TCreateBody
  onOpen: () => void
  renderFields: (disabled: boolean) => ReactNode
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const workspaceId = useAtomValue(currentWorkspaceIdAtom)
  const [open, setOpen] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [progressTask, setProgressTask] = useState<LogExportTaskStatus | null>(null)

  const title = t(($) => $['export.title'], { ns: 'appLog' })
  const closeLabel = t(($) => $['operation.close'], { ns: 'common' })
  const cancelLabel = t(($) => $['operation.cancel'], { ns: 'common' })

  const fileUrlForTask = (taskId: string) =>
    logExportDownloadHref({ workspaceId: workspaceId || undefined, kind, appId, taskId })

  const cancelMutation = useMutation(
    exportsApi.byTaskId.cancel.post.mutationOptions({
      meta: { errorToast: false },
      onSuccess: (_task, { params: cancelParams }) => {
        setProgressTask((current) => {
          if (current?.task_id === cancelParams.task_id) {
            setOpen(false)
            return null
          }
          return current
        })
        toast.success(t(($) => $['export.canceled'], { ns: 'appLog' }))
      },
    }),
  )

  const handleOpenChange = (next: boolean) => {
    if (!next && submitting) return
    if (next) {
      setProgressTask(null)
      setSubmitting(false)
      cancelMutation.reset()
      onOpen()
    } else {
      setProgressTask(null)
    }
    setOpen(next)
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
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
        ) : open && progressTask ? (
          <LogExportProgressContent
            appName={appName}
            byTaskId={exportsApi.byTaskId}
            params={{ ...params, task_id: progressTask.task_id }}
            initialTask={progressTask}
            fileUrl={fileUrlForTask(progressTask.task_id)}
            cancellation={{
              pending:
                cancelMutation.variables?.params.task_id === progressTask.task_id &&
                cancelMutation.isPending,
              failed:
                cancelMutation.variables?.params.task_id === progressTask.task_id &&
                cancelMutation.isError,
              onCancel: () =>
                cancelMutation.mutate({ params: { ...params, task_id: progressTask.task_id } }),
            }}
          />
        ) : open && planState === 'unrestricted' ? (
          <LogExportFiltersContent
            appName={appName}
            timezone={timezone}
            exportsApi={exportsApi}
            params={params}
            query={query}
            previewDescription={previewDescription}
            mapCounts={mapCounts}
            mapLastExport={(task, onViewProgress) =>
              mapLastExport(task, fileUrlForTask(task.task_id), onViewProgress)
            }
            buildCreateBody={buildCreateBody}
            renderFields={renderFields}
            onSubmittingChange={setSubmitting}
            onOpenProgress={setProgressTask}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  )
}
