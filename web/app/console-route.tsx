import type { ComponentType } from 'react'
import type { RouteHandle } from '@/next/navigation'
import { Suspense } from 'react'
import { Outlet, useMatches, useRouteError } from 'react-router'
import { ConsoleWorkspaceBoundary } from './(console)/console-workspace-boundary'
import ConsoleError from './(console)/error'
import ConsoleLayout from './(console)/layout'
import { LoadingPlaceholder } from './components/base/loading-placeholder'
import { useRouteErrorRecovery } from './route-error'

/** Belongs on a route below `ConsoleLayout`, which stays on screen when a page fails. */
export function ConsoleErrorBoundary() {
  const { error, isRecovering, retry } = useRouteErrorRecovery(useRouteError())
  if (isRecovering) return <LoadingPlaceholder className="h-full min-h-40 flex-1" />
  return <ConsoleError error={error} retry={retry} />
}

export function ConsoleRoute() {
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
    <ConsoleWorkspaceBoundary>
      <ConsoleLayout
        detailSidebar={
          DetailSidebarComponent ? (
            <Suspense fallback={null}>
              <DetailSidebarComponent />
            </Suspense>
          ) : null
        }
      >
        <Suspense fallback={<LoadingPlaceholder className="h-full min-h-40 flex-1" />}>
          <Outlet />
        </Suspense>
      </ConsoleLayout>
    </ConsoleWorkspaceBoundary>
  )
}
