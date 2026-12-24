import type { ComponentType, ReactNode } from 'react'
import { Suspense } from 'react'
import { Navigate, Outlet, useLocation, useParams, useRouteError } from 'react-router'
import { getRootI18n } from '@/i18n/instance'
import { canonicalizeRedirectPathname } from '@/utils/url-path'
import { LoadingPlaceholder, StartupPlaceholder } from './components/base/loading-placeholder'
import { I18nProvider } from './components/provider/i18n'
import AppError from './error'
import { TanStackQueryProvider } from './query-provider'
import { useRouteErrorRecovery } from './route-error'

/** Remounts the page when its route params change, so local state never leaks between resources. */
export function RoutePage({ component: Page }: { component: ComponentType }) {
  const params = useParams()
  return <Page key={JSON.stringify(params)} />
}

/** Keeps the layout on screen while the page inside it loads. */
export function RouteLayout({
  component: Layout,
}: {
  component: ComponentType<{ children: ReactNode }>
}) {
  return (
    <Layout>
      <Suspense fallback={<LoadingPlaceholder className="h-full min-h-40 flex-1" />}>
        <Outlet />
      </Suspense>
    </Layout>
  )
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

export function ExploreAppsRedirect() {
  const location = useLocation()
  return <Navigate to={{ pathname: '/', search: location.search, hash: location.hash }} replace />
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
