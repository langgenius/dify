import { createElement, Fragment, Suspense } from 'react'
import { useMatches, useRouteError } from 'react-router'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import MainNavLayout from '@/app/components/main-nav/main-nav-layout'
import { ExtensionSlot } from '@/extensions/slot'
import { useRouteErrorRecovery } from '../error-recovery'
import { getMatchedDetailSidebar } from '../handle'
import { RouteOutlet } from '../helpers'
import { ConsoleError } from './console-error'
import { ConsoleGlobalMounts } from './global-mounts'
import { ConsoleContextProviders, ConsoleRuntimeProviders } from './providers'

/** Belongs on a route below `ConsoleLayout`, which stays on screen when a page fails. */
export function ConsoleErrorBoundary() {
  const { error, isRecovering, retry } = useRouteErrorRecovery(useRouteError())
  if (isRecovering) return <LoadingPlaceholder className="h-full min-h-40 flex-1" />
  return <ConsoleError error={error} retry={retry} />
}

export function Component() {
  const DetailSidebar = getMatchedDetailSidebar(useMatches())

  return (
    <Fragment>
      <ConsoleRuntimeProviders>
        <div className="flex h-dvh flex-col overflow-clip">
          <ConsoleContextProviders>
            <MainNavLayout
              detailSidebar={
                DetailSidebar ? (
                  <Suspense fallback={null}>{createElement(DetailSidebar)}</Suspense>
                ) : null
              }
            >
              <RouteOutlet />
            </MainNavLayout>
            <ConsoleGlobalMounts />
          </ConsoleContextProviders>
        </div>
      </ConsoleRuntimeProviders>
      <ExtensionSlot name="console.layout.mounts" />
    </Fragment>
  )
}
