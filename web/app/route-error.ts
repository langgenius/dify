import { useEffect } from 'react'
import { useLocation, useNavigate } from 'react-router'
import {
  isChunkLoadError,
  reloadForChunkError,
  shouldReloadForChunkError,
} from './chunk-load-error'
import { getQueryClient } from './get-query-client'

function normalizeRouteError(error: unknown): Error {
  if (error instanceof Error) return error
  return new Error(typeof error === 'string' ? error : 'Unexpected route error')
}

export function useRouteErrorRecovery(
  routeError: unknown,
  { resetGlobalQueries = false }: { resetGlobalQueries?: boolean } = {},
) {
  const location = useLocation()
  const navigate = useNavigate()
  const isReloading = shouldReloadForChunkError(routeError)

  useEffect(() => {
    if (isReloading) reloadForChunkError()
  }, [isReloading])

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
    void navigate(`${location.pathname}${location.search}${location.hash}`, {
      replace: true,
      state: location.state,
    })
  }

  return { error: normalizeRouteError(routeError), isReloading, retry }
}
