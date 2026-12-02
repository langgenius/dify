import type { DefaultError, QueryExecuteOptions, QueryKey, QueryMeta } from '@tanstack/react-query'
import type { FocusEvent, PointerEvent } from 'react'
import { noop, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef } from 'react'

export const DEFAULT_HOVER_INTENT_DELAY_MS = 150
export const DEFAULT_FOCUS_INTENT_DELAY_MS = 80

export type IntentPrefetcher = <
  TQueryFnData,
  TError = DefaultError,
  TData = TQueryFnData,
  TQueryData = TQueryFnData,
  TQueryKey extends QueryKey = QueryKey,
  TPageParam = never,
>(
  options: QueryExecuteOptions<TQueryFnData, TError, TData, TQueryData, TQueryKey, TPageParam>,
) => void

export type UsePrefetchOnIntentOptions = {
  /** Disables scheduling and cancels pending intent timers when false. */
  enabled?: boolean
  /** Hover-intent delay in milliseconds before triggering prefetch. Defaults to 150ms. */
  hoverDelayMs?: number
  /** Focus-intent debounce in milliseconds before triggering prefetch. Defaults to 80ms. */
  focusDelayMs?: number
  /** Lazily resolves and runs query prefetches once hover or focus intent settles. */
  onPrefetch: (prefetch: IntentPrefetcher) => void
}

export type PrefetchIntentHandlers = {
  onPointerEnter: (event: PointerEvent<HTMLElement>) => void
  onPointerLeave: (event: PointerEvent<HTMLElement>) => void
  onFocus: (event: FocusEvent<HTMLElement>) => void
  onBlur: (event: FocusEvent<HTMLElement>) => void
}

/**
 * Returns pointer and focus handlers that trigger TanStack Query prefetches only after
 * sustained hover or keyboard focus intent, cancelling pending timers on leave, blur, or unmount.
 */
export function usePrefetchOnIntent({
  enabled = true,
  hoverDelayMs = DEFAULT_HOVER_INTENT_DELAY_MS,
  focusDelayMs = DEFAULT_FOCUS_INTENT_DELAY_MS,
  onPrefetch,
}: UsePrefetchOnIntentOptions): PrefetchIntentHandlers {
  const queryClient = useQueryClient()
  const hoverTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const focusTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const latestStateRef = useRef({ enabled, onPrefetch })

  useEffect(() => {
    latestStateRef.current = { enabled, onPrefetch }
  }, [enabled, onPrefetch])

  const clearHoverTimer = useCallback(() => {
    if (hoverTimerRef.current !== null) {
      clearTimeout(hoverTimerRef.current)
      hoverTimerRef.current = null
    }
  }, [])

  const clearFocusTimer = useCallback(() => {
    if (focusTimerRef.current !== null) {
      clearTimeout(focusTimerRef.current)
      focusTimerRef.current = null
    }
  }, [])

  const cancelAll = useCallback(() => {
    clearHoverTimer()
    clearFocusTimer()
  }, [clearFocusTimer, clearHoverTimer])

  useEffect(() => {
    if (!enabled) cancelAll()
  }, [cancelAll, enabled])

  useEffect(() => cancelAll, [cancelAll])

  const triggerPrefetch = useCallback(() => {
    const { enabled: isEnabled, onPrefetch: runPrefetch } = latestStateRef.current
    if (!isEnabled) return

    const prefetch: IntentPrefetcher = (options) => {
      // Never pass skipToken or missing queryFn to queryClient.query().
      if (typeof options.queryFn !== 'function') return

      const existingQuery = queryClient.getQueryCache().find({
        queryKey: options.queryKey,
        exact: true,
      })
      const hasObservers = (existingQuery?.getObserversCount() ?? 0) > 0
      const silentMeta: QueryMeta | undefined =
        !hasObservers && options.meta?.errorToast === undefined
          ? { ...options.meta, errorToast: false }
          : options.meta

      if (silentMeta !== undefined) {
        void queryClient
          .query({
            ...options,
            meta: silentMeta,
          })
          .catch(noop)
        return
      }

      void queryClient.query(options).catch(noop)
    }

    runPrefetch(prefetch)
  }, [queryClient])

  return useMemo<PrefetchIntentHandlers>(
    () => ({
      onPointerEnter: () => {
        if (!enabled) return
        clearHoverTimer()
        if (hoverDelayMs <= 0) {
          triggerPrefetch()
          return
        }
        hoverTimerRef.current = setTimeout(() => {
          hoverTimerRef.current = null
          triggerPrefetch()
        }, hoverDelayMs)
      },
      onPointerLeave: () => {
        clearHoverTimer()
      },
      onFocus: () => {
        if (!enabled) return
        clearFocusTimer()
        if (focusDelayMs <= 0) {
          triggerPrefetch()
          return
        }
        focusTimerRef.current = setTimeout(() => {
          focusTimerRef.current = null
          triggerPrefetch()
        }, focusDelayMs)
      },
      onBlur: (event) => {
        const nextFocused = event.relatedTarget
        if (
          typeof Node !== 'undefined' &&
          nextFocused instanceof Node &&
          event.currentTarget.contains(nextFocused)
        )
          return
        clearFocusTimer()
      },
    }),
    [clearFocusTimer, clearHoverTimer, enabled, focusDelayMs, hoverDelayMs, triggerPrefetch],
  )
}
