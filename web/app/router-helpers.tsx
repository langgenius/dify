import type { ComponentType, ReactNode } from 'react'
import { Suspense } from 'react'
import { Navigate, Outlet, useLocation, useRouteError } from 'react-router'
import { useParams } from '@/next/navigation'
import { normalizePathname } from '@/utils/url-path'
import { LoadingPlaceholder } from './components/base/loading-placeholder'
import { I18nServerProvider } from './components/provider/i18n-server'
import AppError from './error'
import { TanStackQueryProvider } from './query-provider'
import { normalizeRouteError, useRouteErrorRetry } from './route-error'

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

export function CanonicalPathGuard() {
  const location = useLocation()
  if (location.pathname.length > 1 && location.pathname.endsWith('/')) {
    return (
      <Navigate
        to={{
          pathname: normalizePathname(location.pathname),
          search: location.search,
          hash: location.hash,
        }}
        replace
      />
    )
  }
  return <Outlet />
}

export function RootHydrateFallback() {
  return <div className="min-h-dvh flex-1 bg-background-body" />
}

export function ExploreAppsRedirect() {
  const location = useLocation()
  return <Navigate to={{ pathname: '/', search: location.search, hash: location.hash }} replace />
}

export function AppRouteErrorBoundary() {
  const error = useRouteError()
  const handleRetry = useRouteErrorRetry()
  return <AppError error={normalizeRouteError(error)} retry={handleRetry} />
}

export function RootErrorBoundary() {
  const error = useRouteError()
  const handleRetry = useRouteErrorRetry({ resetGlobalQueries: true })

  return (
    <TanStackQueryProvider>
      <I18nServerProvider>
        <Suspense fallback={<RootHydrateFallback />}>
          <AppError error={normalizeRouteError(error)} retry={handleRetry} />
        </Suspense>
      </I18nServerProvider>
    </TanStackQueryProvider>
  )
}
