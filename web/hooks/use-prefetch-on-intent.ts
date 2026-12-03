import type {
  DefaultError,
  InfiniteData,
  InfiniteQueryExecuteOptions,
  QueryExecuteOptions,
  QueryKey,
  QueryMeta,
} from '@tanstack/react-query'
import type { FocusEvent, PointerEvent } from 'react'
import { noop, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef } from 'react'

export const DEFAULT_HOVER_INTENT_DELAY_MS = 150
export const DEFAULT_FOCUS_INTENT_DELAY_MS = 150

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

export type IntentInfinitePrefetcher = <
  TQueryFnData,
  TError = DefaultError,
  TData = InfiniteData<TQueryFnData>,
  TQueryKey extends QueryKey = QueryKey,
  TPageParam = unknown,
>(
  options: InfiniteQueryExecuteOptions<TQueryFnData, TError, TData, TQueryKey, TPageParam>,
) => void

type IntentPrefetchHelpers = {
  prefetchInfinite: IntentInfinitePrefetcher
}

export type UsePrefetchOnIntentOptions = {
  /** Disables scheduling and cancels pending intent timers when false. */
  enabled?: boolean
  /** Hover-intent delay in milliseconds before triggering prefetch. Defaults to 150ms. */
  hoverDelayMs?: number
  /** Focus-intent debounce in milliseconds before triggering prefetch. Defaults to 150ms. */
  focusDelayMs?: number
  /** When true, also trigger immediately on primary unmodified pointerDown (useful for nav links). */
  prefetchOnPointerDown?: boolean
  /** Lazily resolves and runs query prefetches once hover, focus, or pointerDown intent settles. */
  onPrefetch: (prefetch: IntentPrefetcher, helpers: IntentPrefetchHelpers) => void
}

export type PrefetchIntentHandlers = {
  onPointerEnter: (event: PointerEvent<HTMLElement>) => void
  onPointerLeave: (event: PointerEvent<HTMLElement>) => void
  onPointerDown?: (event: PointerEvent<HTMLElement>) => void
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
  prefetchOnPointerDown = false,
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

  const resolveSilentMeta = useCallback(
    (queryKey: QueryKey, meta: QueryMeta | undefined): QueryMeta | undefined => {
      const existingQuery = queryClient.getQueryCache().find({
        queryKey,
        exact: true,
      })
      const hasObservers = (existingQuery?.getObserversCount() ?? 0) > 0
      return !hasObservers && meta?.errorToast === undefined ? { ...meta, errorToast: false } : meta
    },
    [queryClient],
  )

  const triggerPrefetch = useCallback(() => {
    const { enabled: isEnabled, onPrefetch: runPrefetch } = latestStateRef.current
    if (!isEnabled) return

    const prefetch: IntentPrefetcher = (options) => {
      // Never pass skipToken or missing queryFn to queryClient.query().
      if (typeof options.queryFn !== 'function') return

      const silentMeta = resolveSilentMeta(options.queryKey, options.meta)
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

    const prefetchInfinite: IntentInfinitePrefetcher = (options) => {
      // Never pass skipToken or missing queryFn to queryClient.infiniteQuery().
      if (typeof options.queryFn !== 'function') return

      const silentMeta = resolveSilentMeta(options.queryKey, options.meta)
      if (silentMeta !== undefined) {
        void queryClient
          .infiniteQuery({
            ...options,
            meta: silentMeta,
          })
          .catch(noop)
        return
      }

      void queryClient.infiniteQuery(options).catch(noop)
    }

    runPrefetch(prefetch, { prefetchInfinite })
  }, [queryClient, resolveSilentMeta])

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
      ...(prefetchOnPointerDown
        ? {
            onPointerDown: (event: PointerEvent<HTMLElement>) => {
              if (!enabled) return
              if (
                event.button !== 0 ||
                event.metaKey ||
                event.ctrlKey ||
                event.shiftKey ||
                event.altKey
              )
                return
              cancelAll()
              triggerPrefetch()
            },
          }
        : {}),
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
    [
      cancelAll,
      clearFocusTimer,
      clearHoverTimer,
      enabled,
      focusDelayMs,
      hoverDelayMs,
      prefetchOnPointerDown,
      triggerPrefetch,
    ],
  )
}
