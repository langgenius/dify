import type { PointerEvent } from 'react'
import type { PrefetchQuery } from '@/service/prefetch-query'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { preloadRouteCode } from '@/app/routes/preload'
import { prefetchQuery } from '@/service/prefetch-query'

export const PREFETCH_INTENT_DELAY_MS = 150

type UsePrefetchOnIntentOptions = {
  /** Destination of the link. Its page code is downloaded together with the queries. */
  href?: string
  /** Disables scheduling and cancels a pending prefetch when false. */
  enabled?: boolean
  /** When true, also trigger immediately on primary unmodified pointerDown (useful for nav links). */
  prefetchOnPointerDown?: boolean
  /** The queries to request, read once hover, focus, or pointerDown intent settles. */
  getQueries: () => readonly PrefetchQuery[]
}

/**
 * Returns handlers for a link that prefetch its queries and page code after sustained hover or
 * focus. Leaving, blurring or unmounting the link cancels a pending prefetch.
 */
export function usePrefetchOnIntent({
  href,
  enabled = true,
  prefetchOnPointerDown = false,
  getQueries,
}: UsePrefetchOnIntentOptions) {
  const queryClient = useQueryClient()
  const intentTimeout = useTimeout()

  useEffect(() => {
    if (!enabled) intentTimeout.clear()
  }, [enabled, intentTimeout])

  const prefetch = () => {
    if (href) preloadRouteCode(href)
    for (const query of getQueries()) void prefetchQuery(queryClient, query)
  }
  const schedule = () => {
    if (enabled) intentTimeout.start(PREFETCH_INTENT_DELAY_MS, prefetch)
  }
  const cancel = () => intentTimeout.clear()

  return {
    onPointerEnter: schedule,
    onPointerLeave: cancel,
    onFocus: schedule,
    onBlur: cancel,
    ...(prefetchOnPointerDown && {
      onPointerDown: (event: PointerEvent<HTMLElement>) => {
        if (!enabled || event.button !== 0) return
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
        intentTimeout.clear()
        prefetch()
      },
    }),
  }
}
