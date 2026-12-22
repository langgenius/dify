import type { ComponentType } from 'react'
import type { RouteHandle } from '@/next/navigation'
import { Suspense } from 'react'
import { Outlet, useMatches, useRouteError } from 'react-router'
import ConsoleError from './(console)/error'
import ConsoleLayout from './(console)/layout'
import { LoadingPlaceholder } from './components/base/loading-placeholder'
import { normalizeRouteError, useRouteErrorRetry } from './route-error'

export function ErrorBoundary() {
  const error = useRouteError()
  const handleRetry = useRouteErrorRetry()
  return <ConsoleError error={normalizeRouteError(error)} retry={handleRetry} />
}

export function Component() {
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
  )
}
