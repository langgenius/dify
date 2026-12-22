import type { ComponentType, ReactNode } from 'react'
import { Suspense } from 'react'
import { Navigate, Outlet, useLocation, useRouteError } from 'react-router'
import { useParams } from '@/next/navigation'
import { normalizePathname } from '@/utils/url-path'
import { LoadingPlaceholder } from './components/base/loading-placeholder'
import { I18nServerProvider } from './components/provider/i18n-server'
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

/** `index.html` shows its loading indicator while this is on screen. */
export function RootHydrateFallback() {
  return <div data-app-loading className="min-h-dvh flex-1 bg-background-body" />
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
      <I18nServerProvider>
        <Suspense fallback={<RootHydrateFallback />}>
          <AppError error={error} retry={retry} />
        </Suspense>
      </I18nServerProvider>
    </TanStackQueryProvider>
  )
}
