import type { ReactNode } from 'react'
import { Fragment, Suspense } from 'react'
import { Navigate, Outlet, useLocation, useParams, useRouteError } from 'react-router'
import { getRootI18n } from '@/i18n/instance'
import { canonicalizeRedirectPathname } from '@/utils/url-path'
import { LoadingPlaceholder, StartupPlaceholder } from '../components/base/loading-placeholder'
import { I18nProvider } from '../components/provider/i18n'
import { TanStackQueryProvider } from '../query-provider'
import AppError from './app-error'
import { useRouteErrorRecovery } from './error-recovery'

/** Keeps the surrounding layout mounted while a nested route suspends or loads. */
export function RouteOutlet() {
  return (
    <Suspense fallback={<LoadingPlaceholder className="h-full min-h-40 flex-1" />}>
      <Outlet />
    </Suspense>
  )
}

/**
 * Resets a parameterized leaf route's subtree whenever its route params change, while preserving
 * local state on query-only updates.
 */
export function ParamBoundary({ children }: { children: ReactNode }) {
  const params = useParams()
  return <Fragment key={JSON.stringify(params)}>{children}</Fragment>
}

/** Drops trailing and repeated slashes, which routes ignore but pages compare against pathnames. */
export function CanonicalPathOutlet() {
  const location = useLocation()
  const pathname = canonicalizeRedirectPathname(location.pathname)
  if (pathname !== location.pathname)
    return <Navigate to={{ ...location, pathname }} state={location.state} replace />
  return <Outlet />
}

export function RootHydrateFallback() {
  return <StartupPlaceholder />
}

export function AppRouteErrorBoundary() {
  const { error, isRecovering, retry } = useRouteErrorRecovery(useRouteError())
  if (isRecovering) return <RootHydrateFallback />
  return <AppError error={error} retry={retry} />
}

export function RootErrorBoundary() {
  const { error, isRecovering, retry } = useRouteErrorRecovery(useRouteError(), {
    resetGlobalQueries: true,
  })
  if (isRecovering) return <RootHydrateFallback />

  return (
    <TanStackQueryProvider>
      <I18nProvider i18n={getRootI18n()}>
        <Suspense fallback={<RootHydrateFallback />}>
          <AppError error={error} retry={retry} />
        </Suspense>
      </I18nProvider>
    </TanStackQueryProvider>
  )
}
