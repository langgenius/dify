import * as React from 'react'
import { Zendesk } from '@/app/components/base/zendesk'
import MainNavLayout from '@/app/components/main-nav/server'
import { CommonLayoutGlobalMounts } from './global-mounts'
import { ConsoleContextProviders, ConsoleRuntimeProviders } from './providers'

// Every console route reads request headers/cookies for auth and workspace hydration.
// Declaring force-dynamic lets vinext honor X-Vinext-Mounted-Layouts in production so
// soft navigations skip re-executing CommonLayoutHydrationBoundary.
export const dynamic = 'force-dynamic'

export default async function Layout({
  children,
  detailSidebar,
}: {
  children: React.ReactNode
  detailSidebar: React.ReactNode
}) {
  return (
    <React.Fragment>
      <ConsoleRuntimeProviders>
        <div className="flex h-dvh flex-col overflow-hidden">
          <ConsoleContextProviders>
            <MainNavLayout detailSidebar={detailSidebar}>{children}</MainNavLayout>
            <CommonLayoutGlobalMounts />
          </ConsoleContextProviders>
        </div>
      </ConsoleRuntimeProviders>
      <Zendesk />
    </React.Fragment>
  )
}
