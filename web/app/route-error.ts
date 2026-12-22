import { useLocation, useNavigate } from 'react-router'
import { getQueryClient } from './get-query-client'

export function normalizeRouteError(error: unknown): Error {
  if (error instanceof Error) return error
  return new Error(typeof error === 'string' ? error : 'Unexpected route error')
}

export function useRouteErrorRetry({
  resetGlobalQueries = false,
}: { resetGlobalQueries?: boolean } = {}) {
  const location = useLocation()
  const navigate = useNavigate()

  return () => {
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
}
