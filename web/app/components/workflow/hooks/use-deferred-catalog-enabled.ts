import { useEffect, useState } from 'react'

const IDLE_TIMEOUT_MS = 200

/**
 * Defers background catalog queries until after the initial canvas paint is idle,
 * avoiding network and main-thread contention during first render while still
 * warming the TanStack Query cache before the user edits or publishes.
 */
export const useDeferredCatalogEnabled = (enabled = true) => {
  const [ready, setReady] = useState(false)

  useEffect(() => {
    if (!enabled) return

    if (typeof requestIdleCallback === 'function') {
      const id = requestIdleCallback(() => setReady(true), { timeout: IDLE_TIMEOUT_MS })
      return () => cancelIdleCallback(id)
    }

    const id = setTimeout(() => setReady(true), 0)
    return () => clearTimeout(id)
  }, [enabled])

  return enabled && ready
}
