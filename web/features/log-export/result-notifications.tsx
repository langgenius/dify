'use client'

import type {
  LogExportResultResponse,
  LogExportRetryResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { LogExportResultInput, LogExportResultScope } from './result-state'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import {
  useInfiniteQuery,
  useIsMutating,
  useMutation,
  useMutationState as usePendingMutationValues,
  useQueryClient,
} from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { MAIN_CONTENT_ID } from '@/app/components/main-nav/skip-link'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { useCloudSandboxPlanStatus } from '@/features/logs/filters/cloud-sandbox-retention'
import { subscribeLogExportResultChanges } from '@/service/console/policies/shared'
import { getHttpErrorStatus, isTransientHttpError } from '@/service/http-error'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { describeRequestError } from '@/service/request-error-message'
import { downloadUrl } from '@/utils/download'
import { LogExportResultRetryContent } from './result-retry-dialog'
import {
  logExportResultApi,
  logExportResultInput,
  logExportResultsApi,
  useLogExportResultScope,
  visibleLogExportProgressAtom,
} from './result-state'
import { formatLocalizedDateTime, inclusiveAgentLogEnd, logExportDownloadHref } from './utils'

type Result = LogExportResultResponse
function resultInput(result: Result, query: LogExportResultScope): LogExportResultInput {
  return logExportResultInput(result.kind, result.app_id, result.task_id, query)
}

function canRetryRead(error: unknown) {
  return getHttpErrorStatus(error) === undefined || isTransientHttpError(error)
}

function availableResults(results: Result[], now: number, visibleProgress: ReadonlySet<string>) {
  return [
    ...new Map(
      results
        .filter(
          (result) => Date.parse(result.expires_at) > now && !visibleProgress.has(result.task_id),
        )
        .map((result) => [result.task_id, result]),
    ).values(),
  ]
}

export default function LogExportNotifications() {
  const { workspaceId, accountId, timezone } = useLogExportResultScope()
  const canExport = useAtomValue(isCurrentWorkspaceManagerAtom)
  const plan = useCloudSandboxPlanStatus()
  if (!workspaceId || !accountId || !canExport || plan !== 'unrestricted') return null

  return (
    <LogExportResultTracker
      key={`${workspaceId}:${accountId}`}
      scope={{ workspace_id: workspaceId, account_id: accountId }}
      timezone={timezone}
    />
  )
}

function LogExportResultTracker({
  scope,
  timezone,
}: {
  scope: LogExportResultScope
  timezone: string
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const queryClient = useQueryClient()
  const visibleProgress = useAtomValue(visibleLogExportProgressAtom)
  const narrow = useMediaQuery('(width < 48rem)', {})
  const capacity = narrow ? 1 : 3
  const [first, setFirst] = useState(0)
  const [clock, setClock] = useState(() => Date.now())
  const [retryDialog, setRetryDialog] = useState<{
    result: Result
    task: LogExportRetryResponse
  }>()
  const cardsRef = useRef<HTMLElement>(null)
  const focusedControlRef = useRef<HTMLElement>(null)
  const retryPopupRef = useRef<HTMLDivElement>(null)
  const retryReturnFocusRef = useRef<HTMLElement>(null)
  const liveRegionRef = useRef<HTMLDivElement>(null)
  const observedResultsRef = useRef<{
    ids: Set<string>
    hadResults: boolean
    hasActive: boolean
    announced: string[]
  }>(null)
  const options = logExportResultsApi.get.infiniteOptions({
    input: (offset: number) => ({ query: { ...scope, offset } }),
    initialPageParam: 0,
    getNextPageParam: (page) => page.next_offset ?? undefined,
    staleTime: 0,
    meta: { errorToast: false },
    retry: (count, error) => count < 1 && canRetryRead(error),
    refetchOnMount: 'always',
    refetchOnWindowFocus: 'always',
    refetchOnReconnect: 'always',
    refetchInterval: ({ state }) =>
      state.data?.pages[0]?.has_active && (!state.error || canRetryRead(state.error))
        ? 1500
        : false,
  })
  const query = useInfiniteQuery(options)
  const dismiss = useMutation(logExportResultApi.delete.mutationOptions())
  const consume = useMutation(
    logExportResultApi.delete.mutationOptions({ meta: { errorToast: false } }),
  )
  const retry = useMutation(
    logExportResultApi.post.mutationOptions({ meta: { errorToast: false } }),
  )
  const retryPending = useIsMutating({ mutationKey: logExportResultApi.post.mutationKey() }) > 0
  const dismissing = usePendingMutationValues({
    filters: { mutationKey: logExportResultApi.delete.mutationKey(), status: 'pending' },
    select: (mutation) =>
      (mutation.state.variables as LogExportResultInput | undefined)?.params.task_id,
  })

  const pageResults = query.data?.pages.flatMap((page) => page.results) ?? []
  const now = Math.max(clock, query.dataUpdatedAt)
  const readDenied = query.isError && !canRetryRead(query.error)
  const candidates =
    !query.isFetchedAfterMount || readDenied
      ? []
      : availableResults(pageResults, now, visibleProgress)
  const start = Math.min(first, Math.max(0, candidates.length - 1))
  const shown = candidates.slice(start, start + capacity)
  const more = candidates.length - start - shown.length
  const nextExpiry = Math.min(
    ...pageResults.map((result) => Date.parse(result.expires_at)).filter((expiry) => expiry > now),
  )
  const { fetchNextPage, hasNextPage, isFetching, isError } = query
  const showBackplate = narrow && shown.length === 1 && (more > 0 || hasNextPage)

  function fallbackFocus() {
    return (
      cardsRef.current?.querySelector<HTMLElement>(
        'button:not([disabled]):not([aria-disabled="true"])',
      ) ?? document.querySelector<HTMLElement>(`a[href="#${MAIN_CONTENT_ID}"]`)
    )
  }

  useLayoutEffect(() => {
    const control = focusedControlRef.current
    if (!control || control.isConnected || retryDialog) return
    focusedControlRef.current = null
    if (document.activeElement === document.body) fallbackFocus()?.focus({ preventScroll: true })
  })

  useEffect(() => {
    const pages = query.data?.pages
    const head = pages?.[0]
    if (readDenied) liveRegionRef.current?.replaceChildren()
    if (!query.isFetchedAfterMount || !query.isSuccess || !pages || !head) return
    const previous = observedResultsRef.current
    const ids = previous?.ids ?? new Set<string>()
    let announced = previous?.announced ?? []
    const available = availableResults(
      pages.flatMap((page) => page.results),
      now,
      visibleProgress,
    )
    if (announced.some((id) => !available.some((result) => result.task_id === id))) {
      liveRegionRef.current?.replaceChildren()
      announced = []
    }
    const firstKnown = head.results.findIndex((result) => ids.has(result.task_id))
    // Only newly completed results at the head, never the initial recovery or older pages.
    if (previous && (firstKnown !== -1 || !previous.hadResults || previous.hasActive)) {
      const latest = head.results.slice(0, firstKnown === -1 ? undefined : firstKnown)
      const arrived = availableResults(latest, now, visibleProgress)
      const messages = arrived.map(
        (result) =>
          `${t(($) => $[result.status === 'ready' ? 'export.notificationReady' : 'export.notificationFailed'], { ns: 'appLog' })}: ${result.app_name}`,
      )
      if (messages.length) {
        liveRegionRef.current?.replaceChildren(document.createTextNode(messages.join('\n')))
        announced = arrived.map((result) => result.task_id)
      }
    }
    for (const page of pages) for (const result of page.results) ids.add(result.task_id)
    observedResultsRef.current = {
      ids,
      hadResults: pages.some((page) => page.results.length > 0) || head.next_offset != null,
      hasActive: head.has_active,
      announced,
    }
  }, [now, query.data, query.isFetchedAfterMount, query.isSuccess, readDenied, t, visibleProgress])

  useEffect(() => {
    if (
      !hasNextPage ||
      isFetching ||
      isError ||
      dismissing.length > 0 ||
      retry.isPending ||
      shown.length >= capacity
    )
      return
    void fetchNextPage()
  }, [
    capacity,
    dismissing.length,
    fetchNextPage,
    hasNextPage,
    isError,
    isFetching,
    retry.isPending,
    shown.length,
  ])

  useEffect(() => {
    const refresh = () => {
      void invalidateQueryKeys(queryClient, [logExportResultsApi.get.key()])
    }
    return subscribeLogExportResultChanges(refresh)
  }, [queryClient])

  // An idle tracker still drops a card at its real deadline, without a periodic request.
  useEffect(() => {
    if (!Number.isFinite(nextExpiry)) return
    const timer = window.setTimeout(
      () => {
        setClock(Date.now())
        void invalidateQueryKeys(queryClient, [logExportResultsApi.get.key()])
      },
      Math.max(0, nextExpiry - Date.now() + 1),
    )
    return () => window.clearTimeout(timer)
  }, [nextExpiry, queryClient])

  async function viewMore() {
    let nextStart = start + shown.length
    if (more === 0 && hasNextPage) {
      const next = await fetchNextPage()
      if (next.isError) return
      const nextCandidates = availableResults(
        next.data?.pages.flatMap((page) => page.results) ?? [],
        Math.max(now, next.dataUpdatedAt),
        visibleProgress,
      )
      const lastShown = nextCandidates.findIndex(
        (result) => result.task_id === shown.at(-1)?.task_id,
      )
      if (lastShown === -1 || lastShown === nextCandidates.length - 1) return
      nextStart = lastShown + 1
    }
    setFirst((current) => (current === first ? nextStart : current))
  }

  return (
    <>
      <div
        ref={liveRegionRef}
        role="status"
        aria-live="polite"
        aria-atomic="true"
        className="sr-only"
      />
      {shown.length > 0 && (
        <section
          ref={cardsRef}
          aria-label={t(($) => $['export.title'], { ns: 'appLog' })}
          className="flex w-full shrink-0 flex-col items-end gap-2"
          onFocusCapture={(event) => {
            if (event.target instanceof HTMLElement) focusedControlRef.current = event.target
          }}
          onBlurCapture={(event) => {
            if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget))
              focusedControlRef.current = null
          }}
        >
          {shown.map((result) => (
            <div key={result.task_id} className={cn('relative w-full', showBackplate && 'mb-1.5')}>
              {showBackplate && (
                <div
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-x-2 top-1.5 -bottom-1.5 rounded-xl border border-components-panel-border-subtle bg-components-panel-bg-alt shadow-sm"
                />
              )}
              <LogExportResultCard
                result={result}
                timezone={timezone}
                dismissing={dismissing.includes(result.task_id)}
                retrying={retry.isPending && retry.variables.params.task_id === result.task_id}
                retryDisabled={retry.isPending || retryDialog !== undefined}
                retryError={
                  retry.isError && retry.variables.params.task_id === result.task_id
                    ? retry.error
                    : null
                }
                onDismiss={() => dismiss.mutate(resultInput(result, scope))}
                onAction={() => {
                  if (result.status === 'ready') {
                    const url = logExportDownloadHref({
                      workspaceId: scope.workspace_id,
                      kind: result.kind,
                      appId: result.app_id,
                      taskId: result.task_id,
                    })
                    if (!url) return
                    consume.mutate(resultInput(result, scope))
                    downloadUrl({ url })
                  } else {
                    retry.mutate(resultInput(result, scope), {
                      onSuccess: (task) => {
                        const active = document.activeElement
                        retryReturnFocusRef.current =
                          active instanceof HTMLElement && active !== document.body ? active : null
                        setRetryDialog({ result, task })
                      },
                    })
                  }
                }}
              />
            </div>
          ))}
          {(start > 0 || more > 0 || hasNextPage) && (
            <div className="pointer-events-auto flex items-center justify-end gap-1 rounded-lg bg-components-panel-bg-blur p-0.5 backdrop-blur-[5px]">
              {start > 0 && (
                <Button
                  variant="ghost"
                  size="small"
                  className="px-1.5 font-normal text-text-tertiary not-data-disabled:hover:text-text-secondary"
                  onClick={() => setFirst(0)}
                >
                  {t(($) => $['operation.back'], { ns: 'common' })}
                </Button>
              )}
              {(more > 0 || hasNextPage) && (
                <Button
                  variant="ghost"
                  size="small"
                  loading={query.isFetchingNextPage}
                  className="px-1.5 font-normal text-text-tertiary not-data-disabled:hover:text-text-secondary"
                  onClick={() => void viewMore()}
                >
                  {hasNextPage
                    ? t(($) => $['operation.viewMore'], { ns: 'common' })
                    : t(($) => $['export.notificationMore'], { ns: 'appLog', count: more })}
                </Button>
              )}
            </div>
          )}
        </section>
      )}
      <Dialog
        open={retryDialog !== undefined}
        onOpenChange={(open) => !open && !retryPending && setRetryDialog(undefined)}
      >
        <DialogContent
          ref={retryPopupRef}
          finalFocus={() => {
            const active = document.activeElement
            if (active !== document.body && !retryPopupRef.current?.contains(active)) return false
            return retryReturnFocusRef.current?.isConnected
              ? retryReturnFocusRef.current
              : fallbackFocus()
          }}
        >
          {retryDialog && (
            <LogExportResultRetryContent
              scope={scope}
              result={retryDialog.result}
              initialTask={retryDialog.task}
              onClose={() => setRetryDialog(undefined)}
            />
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}

function LogExportResultCard({
  result,
  timezone,
  dismissing,
  retrying,
  retryDisabled,
  retryError,
  onAction,
  onDismiss,
}: {
  result: Result
  timezone: string
  dismissing: boolean
  retrying: boolean
  retryDisabled: boolean
  retryError: unknown
  onAction: () => void
  onDismiss: () => void
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const { t: tRequestErrors } = useTranslation(['requestErrors'])
  const locale = useLocale()
  const titleId = useId()
  const detailsId = useId()
  const ready = result.status === 'ready'
  const start = result.start && formatLocalizedDateTime(result.start, locale, timezone, 'short')
  const endBound = result.kind === 'agent' ? inclusiveAgentLogEnd(result.end) : result.end
  const end = endBound && formatLocalizedDateTime(endBound, locale, timezone, 'short')
  const range = start
    ? end
      ? t(($) => $['export.lastRange'], { ns: 'appLog', start, end })
      : t(($) => $['export.lastFrom'], { ns: 'appLog', start })
    : end
      ? t(($) => $['export.lastUntil'], { ns: 'appLog', end })
      : t(($) => $['filter.period.allTime'], { ns: 'appLog' })

  return (
    <article
      aria-labelledby={titleId}
      aria-describedby={detailsId}
      className="pointer-events-auto relative w-full overflow-hidden rounded-xl border border-components-panel-border bg-components-panel-bg-blur shadow-lg shadow-shadow-shadow-5 backdrop-blur-[5px]"
    >
      <div
        aria-hidden="true"
        className={cn(
          'pointer-events-none absolute -inset-px bg-linear-to-r to-background-gradient-mask-transparent opacity-40 rtl:bg-linear-to-l',
          ready
            ? 'from-components-badge-status-light-success-halo'
            : 'from-components-badge-status-light-error-halo',
        )}
      />
      <div className="relative flex items-start gap-1 p-3">
        <div className="flex shrink-0 items-center justify-center p-0.5">
          <span
            aria-hidden="true"
            className={
              ready
                ? 'i-ri-checkbox-circle-fill size-5 text-text-success'
                : 'i-ri-error-warning-fill size-5 text-text-destructive'
            }
          />
        </div>
        <div className="flex min-w-0 flex-1 flex-col items-start gap-1 p-1">
          <p
            id={titleId}
            className="w-full min-w-0 system-sm-semibold wrap-break-word text-text-primary"
          >
            {ready
              ? t(($) => $['export.notificationReady'], { ns: 'appLog' })
              : t(($) => $['export.notificationFailed'], { ns: 'appLog' })}
          </p>
          <p
            id={detailsId}
            className="w-full min-w-0 system-xs-regular wrap-anywhere text-text-secondary"
          >
            <span>{result.app_name}</span>
            {' · '}
            <span>{range}</span>
          </p>
          {retryError != null && (
            <p role="alert" className="w-full min-w-0 system-xs-regular text-text-destructive">
              {describeRequestError(retryError, {
                t: tRequestErrors,
                fallback: t(($) => $['export.failed'], { ns: 'appLog' }),
              })}
            </p>
          )}
          <Button
            variant={ready ? 'primary' : 'secondary'}
            size="small"
            loading={retrying}
            disabled={dismissing || (!ready && retryDisabled)}
            focusableWhenDisabled={dismissing || retrying}
            className="mt-2"
            onClick={onAction}
          >
            {ready
              ? t(($) => $['operation.download'], { ns: 'common' })
              : t(($) => $['export.tryAgain'], { ns: 'appLog' })}
          </Button>
        </div>
        <div className="flex shrink-0 items-center justify-center rounded-md p-0.5">
          <IconButton
            size="sm"
            aria-label={t(($) => $['operation.close'], { ns: 'common' })}
            disabled={retrying || dismissing}
            focusableWhenDisabled={dismissing}
            className="focus-visible:bg-state-base-hover"
            onClick={onDismiss}
          >
            <span className="i-ri-close-line size-4" aria-hidden="true" />
          </IconButton>
        </div>
      </div>
    </article>
  )
}
