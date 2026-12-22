import type { ComponentType, ReactNode } from 'react'
import type { RouteHandle } from '@/next/navigation'
import { Suspense } from 'react'
import { Navigate, Outlet, useLocation, useMatches, useNavigate, useRouteError } from 'react-router'
import { ExternalAgentDetailSidebar } from '@/features/agent-v2/external-agent/detail-sidebar'
import { isNotFoundError, useParams } from '@/next/navigation'
import { normalizePathname } from '@/utils/url-path'
import ConsoleError from './(console)/error'
import ConsoleLayout from './(console)/layout'
import ConsoleNotFound from './(console)/not-found'
import { LoadingPlaceholder } from './components/base/loading-placeholder'
import { I18nServerProvider } from './components/provider/i18n-server'
import AppError from './error'
import { getQueryClient } from './get-query-client'
import { TanStackQueryProvider } from './query-provider'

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

function normalizeRouteError(error: unknown): Error {
  if (error instanceof Error) return error
  return new Error(typeof error === 'string' ? error : 'Unexpected route error')
}

function renderRouteControlError(error: unknown): ReactNode | null {
  if (isNotFoundError(error)) {
    return <ConsoleNotFound />
  }
  return null
}

function useRouteErrorRetry({ resetGlobalQueries = false }: { resetGlobalQueries?: boolean } = {}) {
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
  return (
    renderRouteControlError(error) ?? (
      <AppError error={normalizeRouteError(error)} retry={handleRetry} />
    )
  )
}

export function RootErrorBoundary() {
  const error = useRouteError()
  const handleRetry = useRouteErrorRetry({ resetGlobalQueries: true })
  const controlResponse = renderRouteControlError(error)
  if (controlResponse) return controlResponse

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

export function ConsoleErrorBoundary() {
  const error = useRouteError()
  const handleRetry = useRouteErrorRetry()
  return (
    renderRouteControlError(error) ?? (
      <ConsoleError error={normalizeRouteError(error)} retry={handleRetry} />
    )
  )
}

export function ExternalAgentDetailSidebarSlot() {
  const { agentId = '' } = useParams<{ agentId: string }>()
  return <ExternalAgentDetailSidebar agentId={agentId} />
}

export function ConsoleRouteShell() {
  const matches = useMatches()
  let DetailSidebarComponent: ComponentType | undefined
  for (let idx = matches.length - 1; idx >= 0; idx -= 1) {
    const candidate = (matches[idx]?.handle as RouteHandle | undefined)?.detailSidebar
    if (candidate) {
      DetailSidebarComponent = candidate
      break
    }
  }

  return (
    <ConsoleLayout detailSidebar={DetailSidebarComponent ? <DetailSidebarComponent /> : null}>
      <Suspense fallback={<LoadingPlaceholder className="h-full min-h-40 flex-1" />}>
        <Outlet />
      </Suspense>
    </ConsoleLayout>
  )
}
