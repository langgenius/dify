import { useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { usePathname, useSearchParams } from '@/next/navigation'
import { isChunkLoadError, reloadIntoNewBuild } from './chunk-load-error'
import { getQueryClient } from './get-query-client'

function normalizeRouteError(error: unknown): Error {
  if (error instanceof Error) return error
  return new Error(typeof error === 'string' ? error : 'Unexpected route error')
}

export function useRouteErrorRecovery(
  routeError: unknown,
  { resetGlobalQueries = false }: { resetGlobalQueries?: boolean } = {},
) {
  const { hash, state } = useLocation()
  // Unlike the router's location, these include query changes that skipped the router.
  const pathname = usePathname()
  const search = useSearchParams().toString()
  const navigate = useNavigate()
  const [unrecoverableError, setUnrecoverableError] = useState<unknown>()
  const isRecovering = isChunkLoadError(routeError) && routeError !== unrecoverableError

  useEffect(() => {
    if (!isRecovering) return
    let ignore = false
    void reloadIntoNewBuild().then((isReloading) => {
      if (!isReloading && !ignore) setUnrecoverableError(routeError)
    })
    return () => {
      ignore = true
    }
  }, [isRecovering, routeError])

  const retry = () => {
    // The browser and `React.lazy` keep a failed import, so only a new document can load it again.
    if (isChunkLoadError(routeError)) {
      window.location.reload()
      return
    }
    if (resetGlobalQueries) {
      void getQueryClient().resetQueries({
        predicate: (query) => query.state.status === 'error',
      })
    }
    void navigate({ pathname, search, hash }, { replace: true, state })
  }

  return { error: normalizeRouteError(routeError), isRecovering, retry }
}
