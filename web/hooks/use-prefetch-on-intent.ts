import type { FocusEvent, PointerEvent } from 'react'
import type { PrefetchQuery } from '@/service/prefetch-query'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef } from 'react'
import { preloadRouteCode } from '@/app/routes/preload'
import { prefetchQuery } from '@/service/prefetch-query'

export const DEFAULT_HOVER_INTENT_DELAY_MS = 150
export const DEFAULT_FOCUS_INTENT_DELAY_MS = 150

export type UsePrefetchOnIntentOptions = {
  /** Destination of the link. Its page code is downloaded together with the queries. */
  href?: string
  /** Disables scheduling and cancels pending intent timers when false. */
  enabled?: boolean
  /** Hover-intent delay in milliseconds before triggering prefetch. Defaults to 150ms. */
  hoverDelayMs?: number
  /** Focus-intent debounce in milliseconds before triggering prefetch. Defaults to 150ms. */
  focusDelayMs?: number
  /** When true, also trigger immediately on primary unmodified pointerDown (useful for nav links). */
  prefetchOnPointerDown?: boolean
  /** The queries to request, read once hover, focus, or pointerDown intent settles. */
  getQueries: () => readonly PrefetchQuery[]
}

export type PrefetchIntentHandlers = {
  onPointerEnter: (event: PointerEvent<HTMLElement>) => void
  onPointerLeave: (event: PointerEvent<HTMLElement>) => void
  onPointerDown?: (event: PointerEvent<HTMLElement>) => void
  onFocus: (event: FocusEvent<HTMLElement>) => void
  onBlur: (event: FocusEvent<HTMLElement>) => void
}

/**
 * Returns pointer and focus handlers that prefetch queries and the code of the route only after
 * sustained hover or keyboard focus intent, cancelling pending timers on leave, blur, or unmount.
 */
export function usePrefetchOnIntent({
  href,
  enabled = true,
  hoverDelayMs = DEFAULT_HOVER_INTENT_DELAY_MS,
  focusDelayMs = DEFAULT_FOCUS_INTENT_DELAY_MS,
  prefetchOnPointerDown = false,
  getQueries,
}: UsePrefetchOnIntentOptions): PrefetchIntentHandlers {
  const queryClient = useQueryClient()
  const hoverTimeout = useTimeout()
  const focusTimeout = useTimeout()
  const latestStateRef = useRef({ enabled, href, getQueries })

  useEffect(() => {
    latestStateRef.current = { enabled, href, getQueries }
  }, [enabled, href, getQueries])

  useEffect(() => {
    if (!enabled) {
      hoverTimeout.clear()
      focusTimeout.clear()
    }
  }, [enabled, focusTimeout, hoverTimeout])

  const triggerPrefetch = useCallback(() => {
    const { enabled: isEnabled, href: target, getQueries: readQueries } = latestStateRef.current
    if (!isEnabled) return
    if (target) preloadRouteCode(target)

    for (const query of readQueries()) {
      const observerCount =
        queryClient.getQueryCache().find({ queryKey: query.queryKey })?.getObserversCount() ?? 0
      // Nobody asked for this request yet, so its failure stays silent.
      const meta = observerCount > 0 ? query.meta : { errorToast: false as const, ...query.meta }
      void prefetchQuery(queryClient, query, { meta })
    }
  }, [queryClient])

  return useMemo<PrefetchIntentHandlers>(
    () => ({
      onPointerEnter: () => {
        if (!enabled) return
        if (hoverDelayMs <= 0) {
          hoverTimeout.clear()
          triggerPrefetch()
          return
        }
        hoverTimeout.start(hoverDelayMs, triggerPrefetch)
      },
      onPointerLeave: () => {
        hoverTimeout.clear()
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
              hoverTimeout.clear()
              focusTimeout.clear()
              triggerPrefetch()
            },
          }
        : {}),
      onFocus: () => {
        if (!enabled) return
        if (focusDelayMs <= 0) {
          focusTimeout.clear()
          triggerPrefetch()
          return
        }
        focusTimeout.start(focusDelayMs, triggerPrefetch)
      },
      onBlur: (event) => {
        const nextFocused = event.relatedTarget
        if (
          typeof Node !== 'undefined' &&
          nextFocused instanceof Node &&
          event.currentTarget.contains(nextFocused)
        )
          return
        focusTimeout.clear()
      },
    }),
    [
      enabled,
      focusDelayMs,
      focusTimeout,
      hoverDelayMs,
      hoverTimeout,
      prefetchOnPointerDown,
      triggerPrefetch,
    ],
  )
}
