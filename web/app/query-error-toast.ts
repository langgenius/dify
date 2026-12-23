import type { Mutation, Query } from '@tanstack/react-query'
import type { RequestErrorTranslator } from '@/service/request-error-message'
import { ORPCError } from '@orpc/client'
import { MutationCache, onlineManager, QueryCache } from '@tanstack/react-query'
import { getI18n } from 'react-i18next'
import { isAbortError, isNetworkError, isTimeoutError } from '@/service/client-error'
import { isErrorHandled, markErrorHandled } from '@/service/handled-error'
import { getRequestErrorMessage } from '@/service/http-error'
import {
  isExplainedRequestError,
  resolveRequestErrorMessage,
} from '@/service/request-error-message'
import { getRequestErrorTranslator } from '@/service/request-error-translator'
import { toast } from './notifications'

const DEDUPE_WINDOW_MS = 10000
const CONNECTION_TOAST_ID = 'connection-failed'
const PAUSED_MUTATION_TOAST_ID = 'paused-mutation'

type AnyQuery = Query<unknown, unknown, unknown>
type AnyMutation = Mutation<unknown, unknown, unknown, unknown>

/**
 * A failed HTTP request the cache should report. Sign-in failures (401), errors the request
 * layer already presented, client exceptions and aborts are left to their owners.
 */
function getReportableRequestError(error: unknown) {
  if (!(error instanceof ORPCError) || typeof error.status !== 'number') return undefined
  if (error.status < 400 || error.status === 401 || isErrorHandled(error)) return undefined
  return error
}

// Reporting runs outside React too, before i18n may be ready; the toast must never throw.
const actionFailedMessage = () =>
  getI18n()?.t(($) => $['api.actionFailed'], { ns: 'common' }) || 'Action failed'

/**
 * Runs `report` with the request error translations, loading them first when no component has
 * yet. Without i18n, such as before it starts, it gets none and the caller keeps its own text.
 */
function withRequestErrorTranslator(report: (t: RequestErrorTranslator | undefined) => void) {
  const i18n = getI18n()
  const t = getRequestErrorTranslator()
  if (t || !i18n) return report(t)
  i18n.loadNamespaces('requestErrors').then(
    () => report(getRequestErrorTranslator()),
    () => report(undefined),
  )
}

/**
 * The message for a failed request: translated by its code. Without translations it is the
 * caller's text, then the server's own.
 */
function requestErrorMessage(
  error: unknown,
  t: RequestErrorTranslator | undefined,
  fallback?: string,
) {
  if (t) return resolveRequestErrorMessage(error, { t, fallback })
  if (fallback) return { message: fallback, source: 'fallback' as const }
  const serverMessage = getRequestErrorMessage(error)
  if (serverMessage) return { message: serverMessage, source: 'server' as const }
  return { message: actionFailedMessage(), source: 'generic' as const }
}

// A polling query fails once per interval, so a message is shown once per window per query.
const queryToasts = new Map<string, Map<string, number>>()

function clearQueryErrorToasts(query: AnyQuery) {
  queryToasts.delete(query.queryHash)
}

// Retention stays bounded by the queries that failed within the last window.
function pruneExpiredQueryToasts(now: number) {
  for (const [queryHash, messages] of queryToasts) {
    for (const [message, expiresAt] of messages) if (now >= expiresAt) messages.delete(message)
    if (messages.size === 0) queryToasts.delete(queryHash)
  }
}

/**
 * Reports a failed first load and a failed background refetch alike, when the catalog, the server or
 * the query's own text explains it. Any other failed read, such as one without a connection, is left
 * to its owner's error state. `meta.errorMessage` is the query's text for codes the catalog does not
 * know; a query whose owner renders its own error state sets `meta.errorToast: false`.
 */
function reportQueryError(error: unknown, query: AnyQuery) {
  if (query.meta?.errorToast === false) return
  const requestError = getReportableRequestError(error)
  if (!requestError) return
  const errorMessage = query.meta?.errorMessage
  // A read nothing explains stays with its owner's error state, and with a caller that rethrows
  // it, such as a mutation awaiting this query, which reports it with its own text.
  if (!errorMessage && !isExplainedRequestError(requestError)) return
  // Once reported, a caller that rethrows the error must not report it again.
  markErrorHandled(requestError)
  withRequestErrorTranslator((t) => {
    const { message } = requestErrorMessage(requestError, t, errorMessage)

    const now = Date.now()
    pruneExpiredQueryToasts(now)
    const messages = queryToasts.get(query.queryHash) ?? new Map<string, number>()
    queryToasts.set(query.queryHash, messages)
    const expiresAt = messages.get(message)
    if (expiresAt !== undefined && now < expiresAt) return
    messages.set(message, now + DEDUPE_WINDOW_MS)
    toast.error(message)
  })
}

/** Passes the text for a failure to `show`, for an owner that presents it in its own toast. */
export function withRequestErrorMessage(
  error: unknown,
  show: (message: string) => void,
  fallback?: string,
) {
  withRequestErrorTranslator((t) => show(requestErrorMessage(error, t, fallback).message))
}

/**
 * Shows a failure's message once; a caller that rethrows the error stays silent. Without a
 * connection every request fails for the same reason, so those failures share one toast.
 */
function toastRequestError(error: unknown, fallback?: string) {
  markErrorHandled(error)
  withRequestErrorMessage(
    error,
    (message) =>
      isNetworkError(error)
        ? toast.error(message, { id: CONNECTION_TOAST_ID })
        : toast.error(message),
    fallback,
  )
}

/**
 * Reports a failure of a user action that no mutation reports, such as a request awaited outside
 * TanStack Query or a lookup before an install, so no action fails silently. A request error shows
 * its translated message; a network failure, a timeout or another exception shows generic text for
 * its kind. `fallback` is the caller's text for a failure the catalog does not know, and replaces
 * the generic text. A failure that was already reported, a sign-in failure and a cancellation stay
 * silent. Prefer running the action through a mutation.
 */
export function reportRequestError(error: unknown, fallback?: string) {
  if (isAbortError(error) || isErrorHandled(error)) return
  if (error instanceof ORPCError && typeof error.status === 'number') {
    const requestError = getReportableRequestError(error)
    if (requestError) toastRequestError(requestError, fallback)
    return
  }
  toastRequestError(error, fallback)
}

/**
 * Every failed write is a separate user action: one the server rejected, or one that got no
 * response because the connection failed or timed out. A mutation sets `meta.errorMessage` as its
 * text for a failure the catalog does not know, or `meta.errorToast: false` when its owner
 * presents the failure itself. Another exception from its `mutationFn` is left to its owner.
 */
function reportMutationError(error: unknown, mutation: AnyMutation) {
  if (mutation.meta?.errorToast === false || isErrorHandled(error)) return
  if (isNetworkError(error) || isTimeoutError(error) || getReportableRequestError(error))
    toastRequestError(error, mutation.meta?.errorMessage)
}

/**
 * TanStack Query does not fail a mutation that starts offline: it pauses the mutation, and resumes
 * it on reconnect. No error callback runs meanwhile, so a notice explains why the action is still
 * pending, whoever presents its failures. It is shown once until the mutations resume.
 */
function reportPausedMutations(mutationCache: MutationCache) {
  let isNoticeShown = false
  mutationCache.subscribe((event) => {
    if (event.type !== 'updated') return
    if (event.action.type === 'continue' && isNoticeShown) {
      isNoticeShown = false
      toast.dismiss(PAUSED_MUTATION_TOAST_ID)
    }
    // A mutation also pauses while it waits for another one in its `scope`.
    if (event.action.type !== 'pause' || isNoticeShown || onlineManager.isOnline()) return
    withRequestErrorTranslator((t) => {
      if (!t || onlineManager.isOnline()) return
      isNoticeShown = true
      toast.warning(
        t(($) => $['offline.paused']),
        { id: PAUSED_MUTATION_TOAST_ID, timeout: 0 },
      )
    })
  })
}

/**
 * The caches that report request errors; tests opt in to mirror the app's QueryClient.
 * `onMutationSuccess` runs when a mutation's request succeeds, before its callbacks.
 */
export function createErrorToastCaches({
  onMutationSuccess,
}: { onMutationSuccess?: (mutation: AnyMutation) => void } = {}) {
  return {
    queryCache: (() => {
      const queryCache = new QueryCache({
        onError: reportQueryError,
        onSuccess: (_data, query) => clearQueryErrorToasts(query),
      })
      queryCache.subscribe((event) => {
        if (event.type === 'removed') clearQueryErrorToasts(event.query)
      })
      return queryCache
    })(),
    mutationCache: (() => {
      const mutationCache = new MutationCache({
        onSuccess: (_data, _variables, _onMutateResult, mutation) => onMutationSuccess?.(mutation),
        onError: (error, _variables, _onMutateResult, mutation) =>
          reportMutationError(error, mutation),
      })
      reportPausedMutations(mutationCache)
      return mutationCache
    })(),
  }
}
