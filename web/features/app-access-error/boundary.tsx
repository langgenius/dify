import type { PropsWithChildren } from 'react'
import { useAtomValueRawSync } from 'jotai/react'
import { lazy, Suspense, useEffect } from 'react'
import { useLocation, useSearchParams } from 'react-router'
import {
  appAccessErrorAtom,
  appAccessStore,
  captureAppAccessScope,
  getAppAccessScopeKey,
} from './state'

const AppNotAccessible = lazy(() => import('./view'))

export default function AppAccessBoundary({ children }: PropsWithChildren) {
  const { pathname } = useLocation()
  const [searchParams] = useSearchParams()
  const search = searchParams.toString()
  const denial = useAtomValueRawSync(appAccessErrorAtom, { store: appAccessStore })
  const scopeKey = getAppAccessScopeKey(pathname, search, window.location.origin)

  // Stay mounted in the root layout to observe leaving application routes, even
  // when the next page makes no request that would otherwise reset the scope.
  useEffect(() => {
    captureAppAccessScope()
  }, [pathname, search])

  if (denial && denial.scope.key === scopeKey)
    return (
      <Suspense fallback={null}>
        <AppNotAccessible
          clientIp={denial.clientIp}
          quotaDisabled={denial.reason === 'webapp_disabled'}
        />
      </Suspense>
    )

  return children
}
